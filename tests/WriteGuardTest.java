import java.io.IOException;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

public final class WriteGuardTest {
    private static int assertions;
    private static final String BOOT_A = "01234567-0123-4567-89ab-0123456789ab";
    private static final String BOOT_B = "11234567-0123-4567-89ab-0123456789ab";
    private static final String POLICY_A = repeat('a');
    private static final String POLICY_B = repeat('b');
    private static final String TOKEN_A = repeat('1');
    private static final String TOKEN_B = repeat('2');
    private static final String TOKEN_C = repeat('3');

    private static String repeat(char c) {
        char[] chars = new char[64];
        java.util.Arrays.fill(chars, c);
        return new String(chars);
    }

    private static void check(String name, boolean condition) {
        assertions++;
        if (!condition) throw new AssertionError(name);
    }

    private static WriteGuard.Decision claim(Path state, String boot, String policy, String token, long now) {
        return WriteGuard.claim(state, boot, policy, token, now);
    }

    private static Path state(Path directory, String name) {
        return directory.resolve(name + ".state");
    }

    private static void noWriteIfAlreadyEqual(Path state, byte[] before) throws IOException {
        // The caller must skip claim when effective values already match its policy.
        check("caller skips claim on idempotent readback", java.util.Arrays.equals(before, Files.readAllBytes(state)));
    }

    private static void testFirstClaimAndCallerIdempotence(Path directory) throws Exception {
        Path state = state(directory, "first");
        WriteGuard.Decision first = claim(state, BOOT_A, POLICY_A, TOKEN_A, 1000);
        check("first claim allowed", first.allowed && "allowed".equals(first.reason));
        check("first next time", first.nextAllowedSeconds == 1300);
        byte[] before = Files.readAllBytes(state);
        WriteGuard.Decision immediate = claim(state, BOOT_A, POLICY_A, TOKEN_A, 1001);
        check("attempt is counted before binder result", !immediate.allowed && immediate.nextAllowedSeconds == 1300);
        noWriteIfAlreadyEqual(state, before);
    }

    private static void testIntervalAndWindowBoundaries(Path directory) throws Exception {
        Path state = state(directory, "boundaries");
        check("boundary first", claim(state, BOOT_A, POLICY_A, TOKEN_A, 1000).allowed);
        WriteGuard.Decision beforeInterval = claim(state, BOOT_A, POLICY_A, TOKEN_A, 1299);
        check("299 seconds blocked", !beforeInterval.allowed && beforeInterval.nextAllowedSeconds == 1300);
        check("300 second boundary allowed", claim(state, BOOT_A, POLICY_A, TOKEN_A, 1300).allowed);
        check("second interval allowed", claim(state, BOOT_A, POLICY_A, TOKEN_A, 1600).allowed);
        WriteGuard.Decision fullWindow = claim(state, BOOT_A, POLICY_A, TOKEN_A, 1900);
        check("fourth attempt blocked", !fullWindow.allowed && "subscription_window_limit".equals(fullWindow.reason));
        check("window retry timestamp", fullWindow.nextAllowedSeconds == 2800);
        check("exact 1800 second expiry allowed", claim(state, BOOT_A, POLICY_A, TOKEN_A, 2800).allowed);
    }

    private static void testGlobalDsdsBudget(Path directory) throws Exception {
        Path state = state(directory, "global");
        check("dsds a1", claim(state, BOOT_A, POLICY_A, TOKEN_A, 1000).allowed);
        check("dsds b1", claim(state, BOOT_A, POLICY_A, TOKEN_B, 1000).allowed);
        check("dsds a2", claim(state, BOOT_A, POLICY_A, TOKEN_A, 1300).allowed);
        check("dsds b2", claim(state, BOOT_A, POLICY_A, TOKEN_B, 1300).allowed);
        check("dsds a3", claim(state, BOOT_A, POLICY_A, TOKEN_A, 1600).allowed);
        check("dsds b3", claim(state, BOOT_A, POLICY_A, TOKEN_B, 1600).allowed);
        WriteGuard.Decision globalLimit = claim(state, BOOT_A, POLICY_A, TOKEN_C, 1600);
        check("global seventh attempt blocked", !globalLimit.allowed && "global_window_limit".equals(globalLimit.reason));
        check("global retry boundary", globalLimit.nextAllowedSeconds == 2800);
        check("global budget recovers at boundary", claim(state, BOOT_A, POLICY_A, TOKEN_C, 2800).allowed);
    }

    private static void testReadbackFailureStillCounts(Path directory) throws Exception {
        Path state = state(directory, "failed-readback");
        WriteGuard.Decision beforeBinder = claim(state, BOOT_A, POLICY_A, TOKEN_A, 5000);
        check("pre-binder claim allowed", beforeBinder.allowed);
        // Simulate Binder/readback failure: the durable attempt remains and a retry is denied.
        WriteGuard.Decision retry = claim(state, BOOT_A, POLICY_A, TOKEN_A, 5001);
        check("failed attempt retry blocked", !retry.allowed && "per_subscription_interval".equals(retry.reason));
        check("failed attempt retry deadline", retry.nextAllowedSeconds == 5300);
    }

    private static void testLockConflict(Path directory) throws Exception {
        Path state = state(directory, "lock-conflict");
        check("lock fixture", claim(state, BOOT_A, POLICY_A, TOKEN_A, 6000).allowed);
        try (FileChannel channel = FileChannel.open(state, StandardOpenOption.READ, StandardOpenOption.WRITE);
             FileLock held = channel.lock()) {
            WriteGuard.Decision conflict = claim(state, BOOT_A, POLICY_A, TOKEN_A, 6300);
            check("state lock conflict fails closed", !conflict.allowed && "lock_conflict".equals(conflict.reason));
        }
        check("lock conflict did not consume attempt", claim(state, BOOT_A, POLICY_A, TOKEN_A, 6300).allowed);
    }

    private static void testConcurrentClaims(Path directory) throws Exception {
        Path state = state(directory, "concurrent");
        CountDownLatch ready = new CountDownLatch(2);
        CountDownLatch start = new CountDownLatch(1);
        ExecutorService executor = Executors.newFixedThreadPool(2);
        try {
            List<Future<WriteGuard.Decision>> results = new ArrayList<>();
            for (int i = 0; i < 2; i++) {
                results.add(executor.submit(() -> {
                    ready.countDown();
                    start.await();
                    return claim(state, BOOT_A, POLICY_A, TOKEN_A, 7000);
                }));
            }
            ready.await();
            start.countDown();
            int allowed = 0;
            for (Future<WriteGuard.Decision> result : results) if (result.get().allowed) allowed++;
            check("concurrent claims allow exactly one", allowed == 1);
        } finally {
            executor.shutdownNow();
        }
    }

    private static void testCorruptEmptyLargeAndFuture(Path directory) throws Exception {
        Path corrupt = state(directory, "corrupt");
        byte[] damaged = new byte[]{1, 2, 3, 4};
        Files.write(corrupt, damaged);
        WriteGuard.Decision damagedResult = claim(corrupt, BOOT_A, POLICY_A, TOKEN_A, 8000);
        check("corrupt state refused", !damagedResult.allowed && "state_corrupt".equals(damagedResult.reason));
        check("corrupt state preserved", java.util.Arrays.equals(damaged, Files.readAllBytes(corrupt)));

        Path truncated = state(directory, "truncated");
        check("truncated fixture", claim(truncated, BOOT_A, POLICY_A, TOKEN_A, 8000).allowed);
        byte[] valid = Files.readAllBytes(truncated);
        byte[] shortened = java.util.Arrays.copyOf(valid, valid.length - 1);
        Files.write(truncated, shortened, StandardOpenOption.WRITE, StandardOpenOption.TRUNCATE_EXISTING);
        WriteGuard.Decision truncatedResult = claim(truncated, BOOT_A, POLICY_A, TOKEN_A, 8300);
        check("truncated state refused", !truncatedResult.allowed && "state_corrupt".equals(truncatedResult.reason));
        check("truncated state preserved", java.util.Arrays.equals(shortened, Files.readAllBytes(truncated)));

        Path empty = state(directory, "empty");
        Files.createFile(empty);
        WriteGuard.Decision emptyResult = claim(empty, BOOT_A, POLICY_A, TOKEN_A, 8000);
        check("empty state refused", !emptyResult.allowed && "state_corrupt".equals(emptyResult.reason));
        check("empty state preserved", Files.size(empty) == 0);

        Path large = state(directory, "large");
        byte[] tooLarge = new byte[32769];
        Files.write(large, tooLarge);
        WriteGuard.Decision largeResult = claim(large, BOOT_A, POLICY_A, TOKEN_A, 8000);
        check("oversized state refused", !largeResult.allowed && "state_too_large".equals(largeResult.reason));
        check("oversized state preserved", Files.size(large) == tooLarge.length);

        Path future = state(directory, "future");
        check("future fixture", claim(future, BOOT_A, POLICY_A, TOKEN_A, 9000).allowed);
        byte[] before = Files.readAllBytes(future);
        WriteGuard.Decision futureResult = claim(future, BOOT_A, POLICY_A, TOKEN_A, 8999);
        check("future timestamp refused", !futureResult.allowed && "future_timestamp".equals(futureResult.reason));
        check("future state preserved", java.util.Arrays.equals(before, Files.readAllBytes(future)));
    }

    private static void testBootAndPolicyReset(Path directory) throws Exception {
        Path state = state(directory, "identity-reset");
        check("reset fixture", claim(state, BOOT_A, POLICY_A, TOKEN_A, 10000).allowed);
        check("same boot retry blocked", !claim(state, BOOT_A, POLICY_A, TOKEN_A, 10001).allowed);
        check("boot change resets history", claim(state, BOOT_B, POLICY_A, TOKEN_A, 10001).allowed);
        check("policy change resets history", claim(state, BOOT_B, POLICY_B, TOKEN_A, 10002).allowed);

        Path elapsedReset = state(directory, "elapsed-boot-reset");
        check("old boot elapsed fixture", claim(elapsedReset, BOOT_A, POLICY_A, TOKEN_A, 10000).allowed);
        check("boot reset accepts lower elapsed time", claim(elapsedReset, BOOT_B, POLICY_A, TOKEN_A, 10).allowed);

        Path policyFuture = state(directory, "same-boot-policy-future");
        check("same boot future fixture", claim(policyFuture, BOOT_A, POLICY_A, TOKEN_A, 20000).allowed);
        WriteGuard.Decision policyFutureResult = claim(policyFuture, BOOT_A, POLICY_B, TOKEN_A, 19999);
        check("policy change does not bypass same boot future guard",
            !policyFutureResult.allowed && "future_timestamp".equals(policyFutureResult.reason));
    }

    private static void testRelativePath(Path directory) throws Exception {
        String name = "WriteGuard-relative-" + UUID.randomUUID() + ".state";
        Path relative = Paths.get(name);
        check("test path is relative", !relative.isAbsolute());
        WriteGuard.Decision result = claim(relative, BOOT_A, POLICY_A, TOKEN_A, 11000);
        check("relative path refused", !result.allowed && "relative_path".equals(result.reason));
        check("relative path creates no file", !Files.exists(relative));
    }

    private static void deleteTree(Path root) throws IOException {
        if (!Files.exists(root)) return;
        try (java.util.stream.Stream<Path> paths = Files.walk(root)) {
            paths.sorted(Comparator.reverseOrder()).forEach(path -> {
                try { Files.deleteIfExists(path); }
                catch (IOException failure) { throw new RuntimeException(failure); }
            });
        }
    }

    public static void main(String[] args) throws Exception {
        Path directory = Files.createTempDirectory("pixelims-write-guard-");
        try {
            testFirstClaimAndCallerIdempotence(directory);
            testIntervalAndWindowBoundaries(directory);
            testGlobalDsdsBudget(directory);
            testReadbackFailureStillCounts(directory);
            testLockConflict(directory);
            testConcurrentClaims(directory);
            testCorruptEmptyLargeAndFuture(directory);
            testBootAndPolicyReset(directory);
            testRelativePath(directory);
        } finally {
            deleteTree(directory);
        }
        System.out.println("WriteGuard assertions: " + assertions + " passed");
    }
}
