import com.regcheck.model.ValidationConfig;
import com.regcheck.model.ValidationResult;
import com.regcheck.report.Reports;
import com.regcheck.validator.Validator;

import java.io.BufferedWriter;
import java.io.IOException;
import java.lang.management.ManagementFactory;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Random;

/**
 * Synthetic-data benchmark for regcheck (Java standard library only).
 *
 * <p>Measures end-to-end performance of {@link Validator#validate} (CSV load +
 * SHA-256 fingerprinting + rule evaluation + reconciliation) and
 * {@link Reports#buildReport} for 10,000 and 100,000 trade rows, and reports
 * throughput and the scaling ratio between sizes.
 *
 * <p>Build and run from the repository root:
 * <pre>
 *   ./build.sh
 *   java -cp out/classes:out/bench-classes Benchmark
 *   java -cp out/classes:out/bench-classes Benchmark --sizes 10000 100000 \
 *       --repeats 3 --seed 20261218 --json benchmarks/results.json
 * </pre>
 */
public final class Benchmark {

    private static final Instant FIXED_GENERATED_AT = Instant.parse("2026-12-18T12:00:00Z");

    private static final String[][] PORTFOLIO_GROUPS = {
            {"RATES-KRW", "KRW", "IRS"},
            {"RATES-KRW", "KRW", "IRS"},
            {"RATES-USD", "USD", "IRS"},
            {"RATES-USD", "USD", "BOND"},
            {"FX-G10", "EUR", "FX_FORWARD"},
            {"FX-G10", "GBP", "FX_FORWARD"},
            {"FX-G10", "USD", "FX_SWAP"},
            {"FX-G10", "JPY", "FX_SWAP"},
            {"CREDIT-APAC", "USD", "CDS"},
            {"CREDIT-APAC", "USD", "CDS"},
            {"CREDIT-EMEA", "EUR", "CDS"},
            {"EQUITY-DESK", "USD", "EQUITY_SWAP"},
    };

    private Benchmark() {
    }

    record BenchResult(
            int rows,
            int summaryRows,
            int repeats,
            double validateMedianS,
            double validateMinS,
            double reportMedianS,
            double totalMedianS,
            double rowsPerSecond,
            double allocatedMb,
            String status) {

        Map<String, Object> toDict() {
            Map<String, Object> out = new LinkedHashMap<>();
            out.put("rows", rows);
            out.put("summary_rows", summaryRows);
            out.put("repeats", repeats);
            out.put("validate_median_s", validateMedianS);
            out.put("validate_min_s", validateMinS);
            out.put("report_median_s", reportMedianS);
            out.put("total_median_s", totalMedianS);
            out.put("rows_per_second", rowsPerSecond);
            out.put("allocated_mb_per_run", allocatedMb);
            out.put("status", status);
            return out;
        }
    }

    private static String formatCents(long value) {
        String sign = value < 0 ? "-" : "";
        long magnitude = Math.abs(value);
        return String.format(Locale.ROOT, "%s%d.%02d", sign, magnitude / 100, magnitude % 100);
    }

    private record Generated(Path tradesPath, Path summaryPath, int summaryRows) {
    }

    private static Generated generateDataset(Path directory, int rows, long seed) throws IOException {
        Random rng = new Random(seed ^ rows);
        Path tradesPath = directory.resolve("trades_" + rows + ".csv");
        Path summaryPath = directory.resolve("summary_" + rows + ".csv");

        Map<String, long[]> buckets = new LinkedHashMap<>();
        try (BufferedWriter writer = Files.newBufferedWriter(tradesPath, StandardCharsets.UTF_8)) {
            writer.write("trade_id,trade_date,portfolio,instrument_type,currency,"
                    + "notional_amount,net_amount,counterparty_id,status\n");
            for (int index = 0; index < rows; index++) {
                String[] group = PORTFOLIO_GROUPS[rng.nextInt(PORTFOLIO_GROUPS.length)];
                String tradeDate = String.format(Locale.ROOT, "2026-%02d-%02d",
                        rng.nextInt(9) + 1, rng.nextInt(28) + 1);
                long notionalCents = 100_000L + (long) (rng.nextDouble() * (999_999_999_999L - 100_000L + 1L));
                long netCents = -500_000_000L + (long) (rng.nextDouble() * (1_000_000_001L));
                double roll = rng.nextDouble();
                String status;
                if (roll < 0.03) {
                    status = "CANCELLED";
                } else if (roll < 0.15) {
                    status = "MATURED";
                } else {
                    status = "ACTIVE";
                }
                writer.write(String.format(Locale.ROOT,
                        "TR-%07d,%s,%s,%s,%s,%s,%s,CP-%03d,%s%n",
                        index,
                        tradeDate,
                        group[0],
                        group[2],
                        group[1],
                        formatCents(notionalCents),
                        formatCents(netCents),
                        index % 250,
                        status));
                if (!"CANCELLED".equals(status)) {
                    String key = group[0] + "\u0000" + group[1];
                    long[] bucket = buckets.computeIfAbsent(key, k -> new long[3]);
                    bucket[0]++;
                    bucket[1] += notionalCents;
                    bucket[2] += netCents;
                }
            }
        }

        List<String> sortedKeys = new ArrayList<>(buckets.keySet());
        sortedKeys.sort(null);
        try (BufferedWriter writer = Files.newBufferedWriter(summaryPath, StandardCharsets.UTF_8)) {
            writer.write("portfolio,currency,trade_count,total_notional,total_net_amount\n");
            for (String key : sortedKeys) {
                String[] parts = key.split("\u0000", -1);
                long[] bucket = buckets.get(key);
                writer.write(String.format(Locale.ROOT, "%s,%s,%d,%s,%s%n",
                        parts[0], parts[1], bucket[0],
                        formatCents(bucket[1]), formatCents(bucket[2])));
            }
        }
        return new Generated(tradesPath, summaryPath, buckets.size());
    }

    private static double median(List<Double> values) {
        List<Double> sorted = new ArrayList<>(values);
        sorted.sort(null);
        int n = sorted.size();
        if (n % 2 == 1) {
            return sorted.get(n / 2);
        }
        return (sorted.get(n / 2 - 1) + sorted.get(n / 2)) / 2.0;
    }

    /** Bytes allocated on the current thread by one validate + report run. */
    private static double allocatedMbPerRun(Path tradesPath, Path summaryPath) {
        java.lang.management.ThreadMXBean raw = ManagementFactory.getThreadMXBean();
        if (raw instanceof com.sun.management.ThreadMXBean sunBean
                && sunBean.isThreadAllocatedMemorySupported()) {
            sunBean.setThreadAllocatedMemoryEnabled(true);
            long before = sunBean.getThreadAllocatedBytes(Thread.currentThread().threadId());
            ValidationResult result = Validator.validate(tradesPath.toString(), summaryPath.toString());
            Map<String, Object> report = Reports.buildReport(result, FIXED_GENERATED_AT);
            long after = sunBean.getThreadAllocatedBytes(Thread.currentThread().threadId());
            if (!"PASS".equals(report.get("overall_status"))) {
                throw new IllegalStateException("benchmark dataset is not clean: " + result.status());
            }
            return (after - before) / (1024.0 * 1024.0);
        }
        return -1.0;
    }

    private static BenchResult benchmarkSize(int rows, int repeats, long seed, Path workdir)
            throws IOException {
        Generated generated = generateDataset(workdir, rows, seed);
        String trades = generated.tradesPath().toString();
        String summary = generated.summaryPath().toString();
        ValidationConfig config = new ValidationConfig();

        ValidationResult warm = Validator.validate(trades, summary, config);
        if (!"PASS".equals(warm.status())) {
            throw new IllegalStateException("benchmark dataset is not clean: " + warm.status());
        }

        List<Double> validateTimes = new ArrayList<>();
        List<Double> reportTimes = new ArrayList<>();
        List<Double> totalTimes = new ArrayList<>();
        for (int i = 0; i < repeats; i++) {
            long start = System.nanoTime();
            ValidationResult result = Validator.validate(trades, summary, config);
            long mid = System.nanoTime();
            Map<String, Object> report = Reports.buildReport(result, FIXED_GENERATED_AT);
            long end = System.nanoTime();
            double validateS = (mid - start) / 1_000_000_000.0;
            double reportS = (end - mid) / 1_000_000_000.0;
            validateTimes.add(validateS);
            reportTimes.add(reportS);
            totalTimes.add(validateS + reportS);
            if (!"PASS".equals(result.status()) || !"PASS".equals(report.get("overall_status"))) {
                throw new IllegalStateException("benchmark dataset is not clean");
            }
        }

        double validateMedian = median(validateTimes);
        double validateMin = validateTimes.stream().mapToDouble(Double::doubleValue).min().orElse(0);
        double allocated = allocatedMbPerRun(generated.tradesPath(), generated.summaryPath());

        return new BenchResult(
                rows,
                generated.summaryRows(),
                repeats,
                validateMedian,
                validateMin,
                median(reportTimes),
                median(totalTimes),
                validateMedian > 0 ? rows / validateMedian : 0.0,
                allocated,
                "PASS");
    }

    private static String renderMarkdown(List<BenchResult> results) {
        StringBuilder sb = new StringBuilder();
        sb.append("| Trades rows | Summary groups | Repeats | validate median (s) | validate min (s) ")
                .append("| report median (s) | Total median (s) | Trades/sec | Scaling vs smallest ")
                .append("| Allocated MB/run |\n");
        sb.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n");
        double smallest = results.isEmpty() ? 0.0 : results.get(0).validateMedianS();
        for (BenchResult result : results) {
            String scaling = smallest > 0
                    ? String.format(Locale.ROOT, "%.2fx", result.validateMedianS() / smallest)
                    : "-";
            sb.append(String.format(Locale.ROOT,
                    "| %,d | %d | %d | %.4f | %.4f | %.4f | %.4f | %,.0f | %s | %.1f |%n",
                    result.rows(),
                    result.summaryRows(),
                    result.repeats(),
                    result.validateMedianS(),
                    result.validateMinS(),
                    result.reportMedianS(),
                    result.totalMedianS(),
                    result.rowsPerSecond(),
                    scaling,
                    result.allocatedMb()));
        }
        return sb.toString().stripTrailing();
    }

    private static void printUsage() {
        System.out.println("usage: Benchmark [--sizes N [N ...]] [--repeats N] [--seed N] [--json PATH]");
    }

    public static void main(String[] args) throws Exception {
        List<Integer> sizesArg = new ArrayList<>(List.of(10_000, 100_000));
        boolean sizesOverridden = false;
        int repeats = 3;
        long seed = 20261218L;
        String jsonPath = null;

        for (int i = 0; i < args.length; i++) {
            String arg = args[i];
            String value = null;
            int eq = arg.indexOf('=');
            if (eq > 0) {
                value = arg.substring(eq + 1);
                arg = arg.substring(0, eq);
            }
            switch (arg) {
                case "--sizes": {
                    if (!sizesOverridden) {
                        sizesArg = new ArrayList<>();
                        sizesOverridden = true;
                    }
                    List<String> tokens = new ArrayList<>();
                    if (value != null) {
                        tokens.add(value);
                    } else {
                        while (i + 1 < args.length && !args[i + 1].startsWith("--")) {
                            tokens.add(args[++i]);
                        }
                    }
                    if (tokens.isEmpty()) {
                        System.err.println("bench: error: --sizes requires at least one integer");
                        System.exit(2);
                    }
                    for (String token : tokens) {
                        sizesArg.add(Integer.parseInt(token));
                    }
                    break;
                }
                case "--repeats":
                    if (value == null) {
                        value = args[++i];
                    }
                    repeats = Integer.parseInt(value);
                    break;
                case "--seed":
                    if (value == null) {
                        value = args[++i];
                    }
                    seed = Long.parseLong(value);
                    break;
                case "--json":
                    if (value == null) {
                        value = args[++i];
                    }
                    jsonPath = value;
                    break;
                case "-h":
                case "--help":
                    printUsage();
                    return;
                default:
                    System.err.println("bench: error: unrecognized argument " + args[i]);
                    System.exit(2);
            }
        }
        if (repeats < 1) {
            System.err.println("bench: error: --repeats must be >= 1");
            System.exit(2);
        }
        List<Integer> sizes = new ArrayList<>();
        for (int size : sizesArg) {
            if (size > 0 && !sizes.contains(size)) {
                sizes.add(size);
            }
        }
        if (sizes.isEmpty()) {
            System.err.println("bench: error: --sizes must contain positive integers");
            System.exit(2);
        }
        sizes.sort(null);

        List<BenchResult> results = new ArrayList<>();
        Path workdir = Files.createTempDirectory("regcheck-bench-");
        try {
            for (int rows : sizes) {
                results.add(benchmarkSize(rows, repeats, seed, workdir));
            }
        } finally {
            try (var stream = Files.walk(workdir)) {
                stream.sorted(java.util.Comparator.reverseOrder()).forEach(p -> {
                    try {
                        Files.deleteIfExists(p);
                    } catch (IOException ignored) {
                        // best-effort temp cleanup
                    }
                });
            }
        }

        System.out.println("regcheck synthetic benchmark");
        System.out.println("Environment: Java " + System.getProperty("java.version")
                + " on " + System.getProperty("os.name") + " " + System.getProperty("os.arch")
                + "; repeats=" + repeats + ", seed=" + seed);
        System.out.println();
        System.out.println(renderMarkdown(results));
        System.out.println();
        if (results.size() >= 2) {
            BenchResult first = results.get(0);
            BenchResult last = results.get(results.size() - 1);
            double rowRatio = (double) last.rows() / first.rows();
            double timeRatio = first.validateMedianS() > 0
                    ? last.validateMedianS() / first.validateMedianS() : 0.0;
            System.out.printf(Locale.ROOT,
                    "Scaling: %.0fx rows -> %.2fx validate time (ratio-to-linear %.2f)%n",
                    rowRatio, timeRatio, timeRatio / rowRatio);
        }
        if (jsonPath != null) {
            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("java", System.getProperty("java.version"));
            payload.put("platform", System.getProperty("os.name") + " " + System.getProperty("os.arch"));
            payload.put("repeats", repeats);
            payload.put("seed", seed);
            List<Object> resultList = new ArrayList<>();
            for (BenchResult result : results) {
                resultList.add(result.toDict());
            }
            payload.put("results", resultList);
            Path out = Path.of(jsonPath);
            if (out.getParent() != null) {
                Files.createDirectories(out.getParent());
            }
            Files.writeString(out, com.regcheck.json.Json.pretty(payload) + "\n", StandardCharsets.UTF_8);
            System.out.println("JSON results written: " + jsonPath);
        }
    }
}
