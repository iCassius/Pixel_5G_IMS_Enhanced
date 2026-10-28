import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.channels.OverlappingFileLockException;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;
import java.util.zip.CRC32;

/** Persistent, fail-closed rate limiter for framework override attempts. */
public final class WriteGuard {
    public static final long MIN_INTERVAL_SECONDS = 300;
    public static final long WINDOW_SECONDS = 1800;
    public static final int PER_SUBSCRIPTION_LIMIT = 3;
    public static final int GLOBAL_LIMIT = 6;
    public static final int MAX_SUBSCRIPTIONS = 64;
    private static final int MAGIC = 0x57524731; // WRG1
    private static final int VERSION = 1;
    private static final int MAX_STATE_BYTES = 32768;
    private static final Pattern SHA256 = Pattern.compile("[0-9a-f]{64}");
    private static final Pattern BOOT_ID = Pattern.compile(
        "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}");

    public static final class Decision {
        public final boolean allowed;
        public final String reason;
        /** Earliest elapsed second in this boot at which another claim may be allowed, or -1. */
        public final long nextAllowedSeconds;

        private Decision(boolean allowed, String reason, long nextAllowedSeconds) {
            this.allowed = allowed;
            this.reason = reason;
            this.nextAllowedSeconds = nextAllowedSeconds;
        }
    }

    private static final class State {
        String bootId;
        String policySha;
        final List<Long> global = new ArrayList<>();
        final Map<String, List<Long>> subscriptions = new HashMap<>();

        State(String bootId, String policySha) {
            this.bootId = bootId;
            this.policySha = policySha;
        }
    }

    private static final class Blocked extends Exception {
        final String reason;
        final long nextAllowed;

        Blocked(String reason, long nextAllowed) {
            this.reason = reason;
            this.nextAllowed = nextAllowed;
        }
    }

    /**
     * Claims a write slot and durably records it before returning an allowed decision.
     * Call only after the caller has compared effective managed values and found a real change.
     * subscriptionToken must be a SHA-256 digest, not a SIM identity. State paths must be absolute
     * files in a private directory prepared by the privileged caller. nowSeconds must come from
     * SystemClock.elapsedRealtime()/1000 for the supplied bootId.
     */
    public static Decision claim(Path statePath, String bootId, String policySha,
                                 String subscriptionToken, long nowSeconds) {
        if (statePath == null || !statePath.isAbsolute()) return denied("relative_path", -1);
        if (!validIdentity(bootId, policySha, subscriptionToken)) return denied("invalid_identity", -1);
        if (nowSeconds < 0) return denied("invalid_time", -1);

        Path state = statePath.normalize();
        Path parent = state.getParent();
        if (parent == null || state.getFileName() == null ||
            !Files.isDirectory(parent, LinkOption.NOFOLLOW_LINKS) || Files.isSymbolicLink(parent)) {
            return denied("invalid_directory", -1);
        }
        Path bootstrapLock = parent.resolve(state.getFileName().toString() + ".lock");

        try {
            checkRegularOrMissing(bootstrapLock);
            try (FileChannel bootstrap = openBootstrap(bootstrapLock)) {
                FileLock bootstrapFileLock = tryLock(bootstrap);
                if (bootstrapFileLock == null) return denied("lock_conflict", -1);
                try (FileLock ignoredBootstrapLock = bootstrapFileLock) {
                    return claimLocked(state, bootId, policySha, subscriptionToken, nowSeconds);
                }
            }
        } catch (Blocked blocked) {
            return denied(blocked.reason, blocked.nextAllowed);
        } catch (OverlappingFileLockException conflict) {
            return denied("lock_conflict", -1);
        } catch (Exception failure) {
            return denied("io_error", -1);
        }
    }

    private static Decision claimLocked(Path path, String bootId, String policySha,
                                        String token, long now) throws Exception {
        checkRegularOrMissing(path);
        boolean created = false;
        try {
            Files.createFile(path);
            created = true;
        } catch (FileAlreadyExistsException exists) {
            // The bootstrap lock serializes initialization for callers using this API.
        }

        try (FileChannel channel = open(path)) {
            FileLock fileLock = tryLock(channel);
            if (fileLock == null) throw new Blocked("lock_conflict", -1);
            try (FileLock ignoredStateLock = fileLock) {
                long size = channel.size();
                if (size > MAX_STATE_BYTES) throw new Blocked("state_too_large", -1);
                State current;
                if (created && size == 0) {
                    current = new State(bootId, policySha);
                } else {
                    if (size == 0) throw new Blocked("state_corrupt", -1);
                    byte[] encoded = readAll(channel, size);
                    try {
                        current = decode(encoded);
                    } catch (IOException malformed) {
                        throw new Blocked("state_corrupt", -1);
                    }
                    boolean sameBoot = bootId.equals(current.bootId);
                    if (sameBoot && hasFutureTimestamp(current, now))
                        throw new Blocked("future_timestamp", -1);
                    if (!sameBoot || !policySha.equals(current.policySha)) {
                        current = new State(bootId, policySha);
                    }
                }

                boolean pruned = prune(current, now);
                List<Long> attempts = current.subscriptions.get(token);
                if (attempts == null && current.subscriptions.size() >= MAX_SUBSCRIPTIONS) {
                    long next = earliestSubscriptionExpiry(current);
                    if (pruned) persist(channel, current);
                    throw new Blocked("subscription_capacity", next);
                }
                if (attempts == null) attempts = new ArrayList<>();

                long nextAllowed = nextAllowed(current, attempts);
                if (now < nextAllowed) {
                    if (pruned) persist(channel, current);
                    throw new Blocked(blockReason(attempts, current.global, now), nextAllowed);
                }

                attempts.add(now);
                current.global.add(now);
                current.subscriptions.put(token, attempts);
                persist(channel, current);
                return new Decision(true, "allowed", nextAllowed(current, attempts));
            }
        }
    }

    private static String blockReason(List<Long> subscription, List<Long> global, long now) {
        if (!subscription.isEmpty() && now < safeAdd(subscription.get(subscription.size() - 1), MIN_INTERVAL_SECONDS))
            return "per_subscription_interval";
        if (subscription.size() >= PER_SUBSCRIPTION_LIMIT) return "subscription_window_limit";
        if (global.size() >= GLOBAL_LIMIT) return "global_window_limit";
        return "rate_limited";
    }

    private static long nextAllowed(State state, List<Long> subscription) {
        long next = 0;
        if (!subscription.isEmpty()) {
            next = Math.max(next, safeAdd(subscription.get(subscription.size() - 1), MIN_INTERVAL_SECONDS));
        }
        if (subscription.size() >= PER_SUBSCRIPTION_LIMIT) {
            next = Math.max(next, safeAdd(subscription.get(0), WINDOW_SECONDS));
        }
        if (state.global.size() >= GLOBAL_LIMIT) {
            next = Math.max(next, safeAdd(state.global.get(0), WINDOW_SECONDS));
        }
        return next;
    }

    private static long earliestSubscriptionExpiry(State state) {
        long earliest = Long.MAX_VALUE;
        for (List<Long> attempts : state.subscriptions.values()) {
            if (!attempts.isEmpty()) earliest = Math.min(earliest,
                safeAdd(attempts.get(attempts.size() - 1), WINDOW_SECONDS));
        }
        return earliest == Long.MAX_VALUE ? -1 : earliest;
    }

    private static boolean prune(State state, long now) {
        boolean changed = false;
        for (int i = state.global.size() - 1; i >= 0; i--) {
            if (now - state.global.get(i) >= WINDOW_SECONDS) {
                state.global.remove(i);
                changed = true;
            }
        }
        List<String> remove = new ArrayList<>();
        for (Map.Entry<String, List<Long>> entry : state.subscriptions.entrySet()) {
            List<Long> attempts = entry.getValue();
            for (int i = attempts.size() - 1; i >= 0; i--) {
                if (now - attempts.get(i) >= WINDOW_SECONDS) {
                    attempts.remove(i);
                    changed = true;
                }
            }
            if (attempts.isEmpty()) remove.add(entry.getKey());
        }
        for (String token : remove) state.subscriptions.remove(token);
        return changed;
    }

    private static boolean hasFutureTimestamp(State state, long now) {
        for (Long timestamp : state.global) if (timestamp > now) return true;
        for (List<Long> attempts : state.subscriptions.values())
            for (Long timestamp : attempts) if (timestamp > now) return true;
        return false;
    }

    private static byte[] readAll(FileChannel channel, long size) throws IOException {
        if (size > Integer.MAX_VALUE) throw new IOException("state too large");
        ByteBuffer buffer = ByteBuffer.allocate((int) size);
        channel.position(0);
        while (buffer.hasRemaining()) {
            if (channel.read(buffer) < 0) throw new IOException("truncated read");
        }
        return buffer.array();
    }

    private static State decode(byte[] encoded) throws IOException {
        if (encoded.length < 16 || encoded.length > MAX_STATE_BYTES) throw new IOException("invalid size");
        int bodyLength = encoded.length - 4;
        CRC32 crc = new CRC32();
        crc.update(encoded, 0, bodyLength);
        int storedCrc = ByteBuffer.wrap(encoded, bodyLength, 4).getInt();
        if ((int) crc.getValue() != storedCrc) throw new IOException("checksum mismatch");

        DataInputStream input = new DataInputStream(new ByteArrayInputStream(encoded, 0, bodyLength));
        if (input.readInt() != MAGIC || input.readInt() != VERSION) throw new IOException("header mismatch");
        String bootId = input.readUTF();
        String policySha = input.readUTF();
        if (!BOOT_ID.matcher(bootId).matches() || !SHA256.matcher(policySha).matches())
            throw new IOException("invalid identity");
        State state = new State(bootId, policySha);
        int globalCount = input.readInt();
        if (globalCount < 0 || globalCount > GLOBAL_LIMIT) throw new IOException("invalid global count");
        readTimes(input, state.global, globalCount);

        int subscriptionCount = input.readInt();
        if (subscriptionCount < 0 || subscriptionCount > MAX_SUBSCRIPTIONS) throw new IOException("invalid subscription count");
        Set<String> seen = new HashSet<>();
        for (int i = 0; i < subscriptionCount; i++) {
            String token = input.readUTF();
            if (!SHA256.matcher(token).matches() || !seen.add(token)) throw new IOException("invalid subscription token");
            int count = input.readInt();
            if (count < 1 || count > PER_SUBSCRIPTION_LIMIT) throw new IOException("invalid subscription count");
            List<Long> times = new ArrayList<>();
            readTimes(input, times, count);
            state.subscriptions.put(token, times);
        }
        if (input.available() != 0 || !sameTimestampMultiset(state)) throw new IOException("trailing or inconsistent state");
        return state;
    }

    private static void readTimes(DataInputStream input, List<Long> times, int count) throws IOException {
        long previous = -1;
        for (int i = 0; i < count; i++) {
            long time = input.readLong();
            if (time < 0 || time < previous) throw new IOException("invalid timestamp sequence");
            times.add(time);
            previous = time;
        }
    }

    private static boolean sameTimestampMultiset(State state) {
        Map<Long, Integer> expected = new HashMap<>();
        for (List<Long> attempts : state.subscriptions.values())
            for (Long time : attempts) expected.put(time, expected.containsKey(time) ? expected.get(time) + 1 : 1);
        for (Long time : state.global) {
            Integer count = expected.get(time);
            if (count == null) return false;
            if (count == 1) expected.remove(time); else expected.put(time, count - 1);
        }
        return expected.isEmpty();
    }

    private static void persist(FileChannel channel, State state) throws IOException {
        byte[] encoded = encode(state);
        if (encoded.length > MAX_STATE_BYTES) throw new IOException("encoded state too large");
        channel.truncate(0);
        channel.position(0);
        ByteBuffer buffer = ByteBuffer.wrap(encoded);
        while (buffer.hasRemaining()) channel.write(buffer);
        channel.force(true);
    }

    private static byte[] encode(State state) throws IOException {
        ByteArrayOutputStream bodyBytes = new ByteArrayOutputStream();
        DataOutputStream body = new DataOutputStream(bodyBytes);
        body.writeInt(MAGIC);
        body.writeInt(VERSION);
        body.writeUTF(state.bootId);
        body.writeUTF(state.policySha);
        body.writeInt(state.global.size());
        for (Long time : state.global) body.writeLong(time);
        List<String> tokens = new ArrayList<>(state.subscriptions.keySet());
        Collections.sort(tokens);
        body.writeInt(tokens.size());
        for (String token : tokens) {
            List<Long> times = state.subscriptions.get(token);
            body.writeUTF(token);
            body.writeInt(times.size());
            for (Long time : times) body.writeLong(time);
        }
        body.flush();
        byte[] payload = bodyBytes.toByteArray();
        CRC32 crc = new CRC32();
        crc.update(payload);
        ByteArrayOutputStream allBytes = new ByteArrayOutputStream(payload.length + 4);
        allBytes.write(payload);
        DataOutputStream all = new DataOutputStream(allBytes);
        all.writeInt((int) crc.getValue());
        all.flush();
        return allBytes.toByteArray();
    }

    private static FileChannel open(Path path) throws IOException {
        return FileChannel.open(path, StandardOpenOption.READ, StandardOpenOption.WRITE,
            LinkOption.NOFOLLOW_LINKS);
    }

    private static FileChannel openBootstrap(Path path) throws IOException {
        return FileChannel.open(path, StandardOpenOption.CREATE, StandardOpenOption.READ,
            StandardOpenOption.WRITE, LinkOption.NOFOLLOW_LINKS);
    }

    private static FileLock tryLock(FileChannel channel) throws IOException {
        try {
            return channel.tryLock();
        } catch (OverlappingFileLockException conflict) {
            return null;
        }
    }

    private static void checkRegularOrMissing(Path path) throws Blocked {
        if (Files.isSymbolicLink(path) ||
            (Files.exists(path, LinkOption.NOFOLLOW_LINKS) &&
             !Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS))) {
            throw new Blocked("invalid_state_path", -1);
        }
    }

    private static boolean validIdentity(String bootId, String policySha, String token) {
        return bootId != null && BOOT_ID.matcher(bootId).matches() &&
            policySha != null && SHA256.matcher(policySha).matches() &&
            token != null && SHA256.matcher(token).matches();
    }

    private static long safeAdd(long value, long seconds) {
        return value > Long.MAX_VALUE - seconds ? Long.MAX_VALUE : value + seconds;
    }

    private static Decision denied(String reason, long nextAllowed) {
        return new Decision(false, reason, nextAllowed);
    }

    private WriteGuard() {}
}
