package com.regcheck;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.regcheck.json.Json;
import com.regcheck.model.Decimals;
import com.regcheck.model.Finding;
import com.regcheck.model.ValidationConfig;
import com.regcheck.model.ValidationResult;
import com.regcheck.report.Reports;
import com.regcheck.rules.RuleCatalog;
import com.regcheck.validator.Validator;
import java.math.BigDecimal;
import java.math.BigInteger;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.TreeMap;
import java.util.function.Consumer;
import org.junit.jupiter.api.Test;

/**
 * Property-based and fuzz tests for regcheck.
 *
 * <p>Properties covered:
 * <ol>
 *   <li>Permutation invariance of validation and reconciliation.</li>
 *   <li>Conservation laws under trade split / merge and across group totals.</li>
 *   <li>Tamper detection for the report_sha256 integrity hash.</li>
 *   <li>Random malformed-input fuzzing: no crashes, catalogue-consistent findings,
 *       deterministic output, JSON-serializable float-free reports.</li>
 * </ol>
 *
 * <p>All randomized generators use fixed seeds so failures are reproducible.
 */
class PropertyBasedTest extends RegcheckTestCase {

    static final Instant FIXED_TIME = Instant.parse("2026-12-18T12:00:00Z");

    private static final String[] FUZZ_POOL = {
            "",
            " ",
            "N/A",
            "NaN",
            "Infinity",
            "-Infinity",
            "abc",
            "0",
            "-0.00",
            "-5.00",
            "0.001",
            "12345.678",
            "1e3",
            "1e30",
            "9999999999999999999999999.99",
            "2026-13-40",
            "2026-02-29",
            "2019-12-31",
            "2031-01-01",
            "2026-01-05",
            "ZZZ",
            "usd",
            "IRS",
            "SWAP",
            "SETTLED",
            "CANCELLED",
            "ACTIVE",
            "MATURED",
            "US|D",
            "quo\"te",
            "a,b",
            "line\nbreak",
            "한글",
            "+5",
            "-1",
            "true",
            "null",
            "0.1",
            "0.2",
            "100.00",
            "999999999999999999999999.99",
    };

    private static final String[][] GROUPS = {
            {"RATES-KRW", "KRW", "IRS"},
            {"RATES-USD", "USD", "IRS"},
            {"FX-G10", "EUR", "FX_FORWARD"},
            {"FX-G10", "USD", "FX_SWAP"},
            {"CREDIT-APAC", "USD", "CDS"},
    };

    // --------------------------------------------------------------------------
    // Data generators
    // --------------------------------------------------------------------------

    static Map<String, Object> buildTrade(int idx, Object... overrides) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("trade_id", String.format("TR-P-%05d", idx));
        row.put("trade_date", "2026-01-05");
        row.put("portfolio", "RATES-KRW");
        row.put("instrument_type", "IRS");
        row.put("currency", "KRW");
        row.put("notional_amount", "1000000.00");
        row.put("net_amount", "100.00");
        row.put("counterparty_id", String.format("CP-%03d", idx % 17));
        row.put("status", "ACTIVE");
        for (int i = 0; i < overrides.length; i += 2) {
            row.put((String) overrides[i], overrides[i + 1]);
        }
        return row;
    }

    static String centsToPlain(long units) {
        return BigDecimal.valueOf(units, 2).toPlainString();
    }

    /** Build a matching summary from eligible (non-CANCELLED) valid trades. */
    static List<Map<String, Object>> summarize(List<Map<String, Object>> trades) {
        Map<String, Object[]> buckets = new TreeMap<>();
        for (Map<String, Object> trade : trades) {
            if ("CANCELLED".equals(trade.get("status"))) {
                continue;
            }
            String key = trade.get("portfolio") + "\u0000" + trade.get("currency");
            Object[] bucket = buckets.computeIfAbsent(key,
                    k -> new Object[] {0L, Decimals.ZERO, BigDecimal.ZERO});
            bucket[0] = (Long) bucket[0] + 1L;
            bucket[1] = Decimals.add((BigDecimal) bucket[1],
                    new BigDecimal(String.valueOf(trade.get("notional_amount"))));
            bucket[2] = Decimals.add((BigDecimal) bucket[2],
                    new BigDecimal(String.valueOf(trade.get("net_amount"))));
        }
        List<Map<String, Object>> summary = new ArrayList<>();
        for (Map.Entry<String, Object[]> entry : buckets.entrySet()) {
            String[] parts = entry.getKey().split("\u0000", -1);
            Object[] values = entry.getValue();
            summary.add(map(
                    "portfolio", parts[0],
                    "currency", parts[1],
                    "trade_count", String.valueOf(values[0]),
                    "total_notional", Decimals.decStr((BigDecimal) values[1]),
                    "total_net_amount", Decimals.decStr((BigDecimal) values[2])));
        }
        return summary;
    }

    static List<Map<String, Object>> makeValidTrades(Random rng, int count) {
        List<Map<String, Object>> trades = new ArrayList<>();
        for (int idx = 0; idx < count; idx++) {
            String[] group = GROUPS[rng.nextInt(GROUPS.length)];
            int notionalUnits = 100_000 + rng.nextInt(50_000_000 - 100_000 + 1);
            int netCents = -50_000 + rng.nextInt(50_000 - (-50_000) + 1);
            int roll = rng.nextInt(100);
            String status;
            if (roll < 75) {
                status = "ACTIVE";
            } else if (roll < 95) {
                status = "MATURED";
            } else {
                status = "CANCELLED";
            }
            String tradeDate = String.format("2026-%02d-%02d",
                    rng.nextInt(9) + 1, rng.nextInt(28) + 1);
            trades.add(buildTrade(
                    idx,
                    "portfolio", group[0],
                    "currency", group[1],
                    "instrument_type", group[2],
                    "notional_amount", centsToPlain(notionalUnits),
                    "net_amount", centsToPlain(netCents),
                    "status", status,
                    "trade_date", tradeDate));
        }
        return trades;
    }

    static List<String> normalizeFindings(ValidationResult result) {
        List<String> keys = new ArrayList<>();
        for (Finding f : result.findings()) {
            keys.add(String.join("\u0000",
                    f.rule(),
                    f.check(),
                    f.severity(),
                    f.dataset(),
                    String.valueOf(f.field()),
                    String.valueOf(f.value()),
                    f.message()));
        }
        Collections.sort(keys);
        return keys;
    }

    /** Findings as a sorted multiset ignoring row numbers, plus their count. */
    private static void assertPermutationInvariant(RegcheckTestCase test, List<Map<String, Object>> trades) {
        List<Map<String, Object>> summary = summarize(trades);
        ValidationResult baseline = test.runPair(trades, summary);
        Map<String, Object> baselineRecon = baseline.reconciliation().toDict();
        List<String> baselineFindings = normalizeFindings(baseline);

        for (int seed = 1; seed <= 8; seed++) {
            Random rng = new Random(seed);
            List<Map<String, Object>> shuffledTrades = new ArrayList<>();
            for (Map<String, Object> trade : trades) {
                shuffledTrades.add(new LinkedHashMap<>(trade));
            }
            List<Map<String, Object>> shuffledSummary = new ArrayList<>();
            for (Map<String, Object> row : summary) {
                shuffledSummary.add(new LinkedHashMap<>(row));
            }
            Collections.shuffle(shuffledTrades, rng);
            Collections.shuffle(shuffledSummary, rng);
            ValidationResult result = test.runPair(shuffledTrades, shuffledSummary);
            assertEquals(baseline.status(), result.status());
            assertEquals(baseline.errorCount(), result.errorCount());
            assertEquals(baseline.warningCount(), result.warningCount());
            assertEquals(baselineRecon, result.reconciliation().toDict());
            assertEquals(baselineFindings, normalizeFindings(result));
        }
    }

    // ==========================================================================
    // 1. Permutation invariance
    // ==========================================================================

    @Test
    void test_clean_dataset_is_permutation_invariant() {
        Random rng = new Random(20261218);
        List<Map<String, Object>> trades = makeValidTrades(rng, 24);
        ValidationResult result = runPair(trades, summarize(trades));
        assertEquals("PASS", result.status(), result.findings().toString());
        assertPermutationInvariant(this, trades);
    }

    @Test
    void test_mixed_valid_and_invalid_rows_are_permutation_invariant() {
        Random rng = new Random(42);
        List<Map<String, Object>> trades = makeValidTrades(rng, 30);
        List<Map<String, Object>> summary = summarize(trades);
        trades.get(2).put("currency", "ZZZ");
        trades.get(5).put("trade_date", "2026-13-40");
        trades.get(7).put("notional_amount", "-5.00");
        trades.get(9).put("net_amount", "999999999999.00");
        trades.get(11).put("status", "SETTLED");
        trades.get(13).put("instrument_type", "SWAP");
        trades.get(15).put("counterparty_id", "");
        trades.get(17).put("notional_amount", "1234.567");
        if (!summary.isEmpty()) {
            List<Map<String, Object>> mutatedSummary = new ArrayList<>();
            for (Map<String, Object> row : summary) {
                mutatedSummary.add(new LinkedHashMap<>(row));
            }
            mutatedSummary.get(0).put("total_notional", "1.00");
            ValidationResult baseline = runPair(trades, mutatedSummary);
            assertTrue(baseline.status().contains("FAIL"));
            for (int seed = 1; seed <= 5; seed++) {
                Random rng2 = new Random(seed);
                List<Map<String, Object>> shuffledTrades = new ArrayList<>();
                for (Map<String, Object> trade : trades) {
                    shuffledTrades.add(new LinkedHashMap<>(trade));
                }
                List<Map<String, Object>> shuffledSummary = new ArrayList<>();
                for (Map<String, Object> row : mutatedSummary) {
                    shuffledSummary.add(new LinkedHashMap<>(row));
                }
                Collections.shuffle(shuffledTrades, rng2);
                Collections.shuffle(shuffledSummary, rng2);
                ValidationResult result = runPair(shuffledTrades, shuffledSummary);
                assertEquals(baseline.status(), result.status());
                assertEquals(baseline.errorCount(), result.errorCount());
                assertEquals(baseline.warningCount(), result.warningCount());
                assertEquals(baseline.reconciliation().toDict(), result.reconciliation().toDict());
                assertEquals(normalizeFindings(baseline), normalizeFindings(result));
            }
        }
    }

    // ==========================================================================
    // 2. Conservation laws (split / merge and group-total conservation)
    // ==========================================================================

    @Test
    void test_split_and_merge_preserve_reconciliation_totals() {
        Random rng = new Random(7);
        for (int trial = 0; trial < 25; trial++) {
            long totalUnits = 10_000 + rng.nextInt(900_000_000 - 10_000 + 1);
            long partAUnits = 1 + rng.nextInt((int) (totalUnits - 1));
            long partBUnits = totalUnits - partAUnits;
            if (partAUnits < 1 || partBUnits < 1) {
                continue;
            }
            long netA = -100_000 + rng.nextInt(100_000 - (-100_000) + 1);
            long netB = -100_000 + rng.nextInt(100_000 - (-100_000) + 1);
            long netTotal = netA + netB;

            Map<String, Object> original = buildTrade(
                    1,
                    "notional_amount", centsToPlain(totalUnits),
                    "net_amount", centsToPlain(netTotal));
            List<Map<String, Object>> summaryOne = List.of(map(
                    "portfolio", "RATES-KRW",
                    "currency", "KRW",
                    "trade_count", "1",
                    "total_notional", centsToPlain(totalUnits),
                    "total_net_amount", centsToPlain(netTotal)));
            ValidationResult single = runPair(List.of(original), summaryOne);
            assertEquals("PASS", single.status(), "trial " + trial);

            List<Map<String, Object>> splitTrades = List.of(
                    buildTrade(2, "notional_amount", centsToPlain(partAUnits),
                            "net_amount", centsToPlain(netA)),
                    buildTrade(3, "notional_amount", centsToPlain(partBUnits),
                            "net_amount", centsToPlain(netB)));
            List<Map<String, Object>> summaryTwo = List.of(map(
                    "portfolio", "RATES-KRW",
                    "currency", "KRW",
                    "trade_count", "2",
                    "total_notional", centsToPlain(totalUnits),
                    "total_net_amount", centsToPlain(netTotal)));
            ValidationResult split = runPair(splitTrades, summaryTwo);
            assertEquals("PASS", split.status(), "trial " + trial);
            assertEquals(
                    new BigDecimal((String) single.reconciliation().totals().get("ledger_total_notional")),
                    new BigDecimal((String) split.reconciliation().totals().get("ledger_total_notional")));
            assertEquals(
                    new BigDecimal((String) single.reconciliation().totals().get("ledger_total_net_amount")),
                    new BigDecimal((String) split.reconciliation().totals().get("ledger_total_net_amount")));
            assertEquals(2, split.reconciliation().totals().get("ledger_trade_count"));

            Map<String, Object> mergedTrade = buildTrade(
                    4,
                    "notional_amount", centsToPlain(totalUnits),
                    "net_amount", centsToPlain(netTotal));
            ValidationResult merged = runPair(List.of(mergedTrade), summaryOne);
            assertEquals("PASS", merged.status(), "trial " + trial);
            assertEquals(
                    new BigDecimal((String) single.reconciliation().totals().get("ledger_total_notional")),
                    new BigDecimal((String) merged.reconciliation().totals().get("ledger_total_notional")));
            assertEquals(1, merged.reconciliation().totals().get("ledger_trade_count"));
        }
    }

    @Test
    void test_group_totals_conserve_overall_totals() {
        Random rng = new Random(99);
        List<Map<String, Object>> trades = makeValidTrades(rng, 40);
        List<Map<String, Object>> summary = summarize(trades);
        // Inject two malformed rows so excluded-error accounting is exercised.
        trades.get(3).put("notional_amount", "bad");
        trades.get(8).put("status", "BOGUS");
        ValidationResult result = runPair(trades, summary);
        Map<String, Object> totals = result.reconciliation().totals();
        List<Map<String, Object>> groups = result.reconciliation().groups();

        int groupCountSum = 0;
        BigDecimal groupNotionalSum = BigDecimal.ZERO;
        BigDecimal groupNetSum = BigDecimal.ZERO;
        for (Map<String, Object> group : groups) {
            groupCountSum += (Integer) group.get("ledger_trade_count");
            groupNotionalSum = groupNotionalSum.add(new BigDecimal((String) group.get("ledger_total_notional")));
            groupNetSum = groupNetSum.add(new BigDecimal((String) group.get("ledger_total_net_amount")));
        }
        assertEquals(totals.get("ledger_trade_count"), groupCountSum);
        assertEquals(0, groupNotionalSum.compareTo(
                new BigDecimal((String) totals.get("ledger_total_notional"))));
        assertEquals(0, groupNetSum.compareTo(
                new BigDecimal((String) totals.get("ledger_total_net_amount"))));
        // Partition identity: every ledger row is either an error row, an
        // excluded-status row, or counted in the eligible ledger.
        assertEquals(
                totals.get("trade_rows_total"),
                ((Integer) totals.get("trade_rows_excluded_error"))
                        + ((Integer) totals.get("trade_rows_excluded_status"))
                        + ((Integer) totals.get("ledger_trade_count")));
        // Every ledger group appears in the summary and vice versa.
        assertEquals(totals.get("ledger_groups"), totals.get("summary_groups"));
        assertEquals(
                ((Integer) totals.get("matched_groups")) + ((Integer) totals.get("mismatched_groups")),
                groups.size());
    }

    @Test
    void test_decimal_split_identity_with_tenths_avoids_binary_float_noise() {
        // 0.1 + 0.2 is exactly 0.3 in Decimal; with zero tolerance a binary
        // float implementation would report a phantom mismatch.
        ValidationConfig config = ValidationConfig.fromDict(map("reconciliation_tolerance", "0"));
        List<Map<String, Object>> trades = List.of(
                buildTrade(1, "notional_amount", "1000000.00", "net_amount", "0.10"),
                buildTrade(2, "notional_amount", "1000000.00", "net_amount", "0.20"));
        List<Map<String, Object>> summary = List.of(map(
                "portfolio", "RATES-KRW",
                "currency", "KRW",
                "trade_count", "2",
                "total_notional", "2000000.00",
                "total_net_amount", "0.30"));
        ValidationResult result = runPair(trades, summary, config);
        assertEquals("PASS", result.status());
        assertEquals("0.00", result.reconciliation().totals().get("net_difference"));
    }

    // ==========================================================================
    // 3. Tampered report detection
    // ==========================================================================

    private Map<String, Object> buildSampleReport() {
        List<Map<String, Object>> trades = makeValidTrades(new Random(5), 12);
        trades.get(1).put("currency", "ZZZ");
        trades.get(4).put("notional_amount", "0.00");
        ValidationResult result = runPair(trades, summarize(trades));
        return Reports.buildReport(result, FIXED_TIME);
    }

    private static Map<String, Object> deepCopy(Map<String, Object> report) {
        return asMap(Json.parse(Json.pretty(report)));
    }

    private static void collectLeaves(Object node, List<Object> path,
            List<List<Object>> leaves, List<Object> values) {
        if (node instanceof Map<?, ?> map) {
            for (Map.Entry<?, ?> entry : map.entrySet()) {
                if (path.isEmpty() && Reports.REPORT_HASH_FIELD.equals(entry.getKey())) {
                    continue;
                }
                List<Object> child = new ArrayList<>(path);
                child.add(String.valueOf(entry.getKey()));
                collectLeaves(entry.getValue(), child, leaves, values);
            }
        } else if (node instanceof List<?> list) {
            for (int i = 0; i < list.size(); i++) {
                List<Object> child = new ArrayList<>(path);
                child.add(i);
                collectLeaves(list.get(i), child, leaves, values);
            }
        } else {
            leaves.add(path);
            values.add(node);
        }
    }

    @Test
    void test_untampered_report_verifies() {
        Map<String, Object> report = buildSampleReport();
        String hash = (String) report.get(Reports.REPORT_HASH_FIELD);
        assertEquals(Reports.computeReportSha256(report), hash);
        var verification = Reports.verifyReportDict(report, "<memory>", false, null);
        assertTrue(verification.valid());
        assertEquals(hash, verification.storedSha256());
        assertEquals(hash, verification.computedSha256());
    }

    @Test
    void test_tampering_any_field_invalidates_the_report() {
        Map<String, Object> report = buildSampleReport();
        List<Object[]> mutations = new ArrayList<>();
        mutations.add(new Object[] {"overall_status",
                (Consumer<Map<String, Object>>) r -> r.put("overall_status", "PASS")});
        mutations.add(new Object[] {"counts",
                (Consumer<Map<String, Object>>) r -> asMap(r.get("counts")).put("errors", 0)});
        mutations.add(new Object[] {"finding_message",
                (Consumer<Map<String, Object>>) r ->
                        asMap(asList(r.get("findings")).get(0)).put("message", "benign")});
        mutations.add(new Object[] {"finding_removed",
                (Consumer<Map<String, Object>>) r -> {
                    List<Object> findings = asList(r.get("findings"));
                    findings.remove(findings.size() - 1);
                }});
        mutations.add(new Object[] {"input_sha256",
                (Consumer<Map<String, Object>>) r ->
                        asMap(asList(r.get("inputs")).get(0)).put("sha256", "0".repeat(64))});
        mutations.add(new Object[] {"parameter",
                (Consumer<Map<String, Object>>) r ->
                        asMap(r.get("parameters")).put("max_notional", "1")});
        mutations.add(new Object[] {"reconciliation_total",
                (Consumer<Map<String, Object>>) r ->
                        asMap(asMap(r.get("reconciliation")).get("totals"))
                                .put("ledger_total_notional", "0")});
        mutations.add(new Object[] {"error_rows",
                (Consumer<Map<String, Object>>) r ->
                        asMap(r.get("error_rows")).put("trades", new ArrayList<>())});
        mutations.add(new Object[] {"extra_field",
                (Consumer<Map<String, Object>>) r -> r.put("injected", true)});
        mutations.add(new Object[] {"stored_hash_corrupted",
                (Consumer<Map<String, Object>>) r ->
                        r.put(Reports.REPORT_HASH_FIELD, "f".repeat(64))});
        mutations.add(new Object[] {"stored_hash_removed",
                (Consumer<Map<String, Object>>) r -> r.remove(Reports.REPORT_HASH_FIELD)});

        for (Object[] mutation : mutations) {
            String name = (String) mutation[0];
            @SuppressWarnings("unchecked")
            Consumer<Map<String, Object>> mutate = (Consumer<Map<String, Object>>) mutation[1];
            Map<String, Object> tampered = deepCopy(report);
            mutate.accept(tampered);
            var verification = Reports.verifyReportDict(tampered, "<memory>", false, null);
            assertFalse(verification.valid(),
                    name + " should be detected as tampered: " + verification.reason());
        }
    }

    @Test
    void test_random_leaf_tampering_is_always_detected() {
        Map<String, Object> report = buildSampleReport();
        List<List<Object>> leaves = new ArrayList<>();
        List<Object> values = new ArrayList<>();
        collectLeaves(report, List.of(), leaves, values);
        Random rng = new Random(1234);
        for (int i = 0; i < 20; i++) {
            int pick = rng.nextInt(leaves.size());
            List<Object> path = leaves.get(pick);
            Object value = values.get(pick);
            Map<String, Object> tampered = deepCopy(report);
            Object parent = tampered;
            for (int p = 0; p < path.size() - 1; p++) {
                Object key = path.get(p);
                parent = parent instanceof Map<?, ?> map
                        ? map.get(key) : ((List<?>) parent).get((Integer) key);
            }
            Object lastKey = path.get(path.size() - 1);
            Object replacement = value instanceof String ? value + "tampered" : 1234567L;
            if (parent instanceof Map<?, ?> map) {
                @SuppressWarnings("unchecked")
                Map<String, Object> mutable = (Map<String, Object>) map;
                mutable.put((String) lastKey, replacement);
            } else {
                @SuppressWarnings("unchecked")
                List<Object> mutable = (List<Object>) parent;
                mutable.set((Integer) lastKey, replacement);
            }
            var verification = Reports.verifyReportDict(tampered, "<memory>", false, null);
            assertFalse(verification.valid(), "tamper at " + path + " was not detected");
        }
    }

    @Test
    void test_json_reformatting_does_not_break_validity() {
        Map<String, Object> report = buildSampleReport();
        // Reserialize (indentation / key order change) - canonical payload sorts keys.
        Map<String, Object> reserialized = asMap(Json.parse(Json.pretty(report)));
        assertTrue(Reports.verifyReportDict(reserialized, "<memory>", false, null).valid());
        // Reorder top-level keys (canonical payload sorts keys).
        Map<String, Object> reordered = new LinkedHashMap<>();
        List<String> keys = new ArrayList<>(reserialized.keySet());
        Collections.reverse(keys);
        for (String key : keys) {
            reordered.put(key, reserialized.get(key));
        }
        assertTrue(Reports.verifyReportDict(reordered, "<memory>", false, null).valid());
    }

    @Test
    void test_cli_verify_report_exit_codes() throws Exception {
        Map<String, Object> report = buildSampleReport();
        Path reportPath = tmp.resolve("audit_report.json");
        Files.writeString(reportPath, Json.pretty(report));

        CliResult cli = invokeCli("--verify-report", reportPath.toString());
        assertEquals(0, cli.code(), cli.stdout());
        assertTrue(cli.stdout().contains("Integrity: VALID"));

        Map<String, Object> tampered = deepCopy(report);
        tampered.put("overall_status", "PASS");
        Path tamperedPath = tmp.resolve("tampered.json");
        Files.writeString(tamperedPath, Json.pretty(tampered));
        cli = invokeCli("--verify-report", tamperedPath.toString());
        assertEquals(1, cli.code());
        assertTrue(cli.stdout().contains("Integrity: INVALID"));

        cli = invokeCli("--verify-report", tmp.resolve("missing.json").toString());
        assertEquals(2, cli.code());
        assertTrue(cli.stderr().contains("regcheck: error:"));

        Path badJsonPath = tmp.resolve("bad.json");
        Files.writeString(badJsonPath, "{not json");
        cli = invokeCli("--verify-report", badJsonPath.toString());
        assertEquals(2, cli.code());
    }

    // ==========================================================================
    // 4. Random malformed-input fuzzing
    // ==========================================================================

    private static boolean containsFloatingPoint(Object node) {
        if (node instanceof Double || node instanceof Float || node instanceof BigDecimal) {
            return true;
        }
        if (node instanceof Map<?, ?> map) {
            for (Object value : map.values()) {
                if (containsFloatingPoint(value)) {
                    return true;
                }
            }
        }
        if (node instanceof List<?> list) {
            for (Object item : list) {
                if (containsFloatingPoint(item)) {
                    return true;
                }
            }
        }
        return false;
    }

    private void assertResultInvariants(ValidationResult result, int tradeRows, int summaryRows) {
        assertTrue(List.of("PASS", "PASS_WITH_WARNINGS", "FAIL").contains(result.status()));
        for (Finding finding : result.findings()) {
            assertTrue(RuleCatalog.RULE_CATALOG.containsKey(finding.rule()), finding.rule());
            Map<String, String> meta = RuleCatalog.RULE_CATALOG.get(finding.rule());
            assertEquals(meta.get("check"), finding.check());
            assertEquals(meta.get("severity"), finding.severity());
            if (finding.row() != null) {
                int limit = "trades".equals(finding.dataset()) ? tradeRows : summaryRows;
                assertTrue(finding.row() >= 1, "row=" + finding.row());
                assertTrue(finding.row() <= limit, "row=" + finding.row() + " limit=" + limit);
            }
        }

        List<Integer> tradesErrorRows = new ArrayList<>(result.errorRows().get("trades"));
        List<Integer> sorted = new ArrayList<>(tradesErrorRows);
        Collections.sort(sorted);
        assertEquals(sorted, tradesErrorRows);
        List<Integer> summaryErrorRows = new ArrayList<>(result.errorRows().get("summary"));
        List<Integer> sortedSummary = new ArrayList<>(summaryErrorRows);
        Collections.sort(sortedSummary);
        assertEquals(sortedSummary, summaryErrorRows);

        Map<String, Object> totals = result.reconciliation().totals();
        assertEquals(
                totals.get("trade_rows_total"),
                ((Integer) totals.get("trade_rows_excluded_error"))
                        + ((Integer) totals.get("trade_rows_excluded_status"))
                        + ((Integer) totals.get("ledger_trade_count")));
        // Totals must always be parseable plain decimals (no scientific notation).
        for (String key : List.of(
                "ledger_total_notional",
                "summary_total_notional",
                "notional_difference",
                "ledger_total_net_amount",
                "summary_total_net_amount",
                "net_difference")) {
            String text = (String) totals.get(key);
            assertFalse(text.contains("E") || text.contains("e"), key + "=" + text);
            new BigDecimal(text); // throws if malformed
        }

        Map<String, Object> report = Reports.buildReport(result, FIXED_TIME);
        assertFalse(containsFloatingPoint(report), "report must not contain floats");
        String text = Json.pretty(report);
        var verification = Reports.verifyReportDict(
                asMap(Json.parse(text)), "<memory>", false, null);
        assertTrue(verification.valid(), verification.reason());

        // Determinism: re-running on the same files yields identical output.
        ValidationResult repeat = Validator.validate(
                result.datasets().get(0).path(), result.datasets().get(1).path());
        assertEquals(result.findings(), repeat.findings());
        assertEquals(result.reconciliation().toDict(), repeat.reconciliation().toDict());
    }

    private Map<String, Object> randomCsvRow(Random rng, List<String> header) {
        Map<String, Object> row = new LinkedHashMap<>();
        for (String column : header) {
            if ("trade_id".equals(column)) {
                row.put(column, String.format("TR-%03d", rng.nextInt(1000)));
            } else if ("portfolio".equals(column)) {
                String[] choices = {"RATES-KRW", "FX-G10", "CREDIT-APAC", "", "한글"};
                row.put(column, choices[rng.nextInt(choices.length)]);
            } else {
                row.put(column, FUZZ_POOL[rng.nextInt(FUZZ_POOL.length)]);
            }
        }
        return row;
    }

    private Object randomJsonValue(Random rng) {
        int kind = rng.nextInt(6);
        switch (kind) {
            case 0:
                return null;
            case 1: {
                boolean[] choices = {true, false};
                return choices[rng.nextInt(choices.length)];
            }
            case 2: {
                long[] choices = {0L, -1L, 7L, 1_000_000_000_000L};
                return choices[rng.nextInt(choices.length)];
            }
            case 3: {
                double[] choices = {0.1, 0.2, 123.45, 1e12};
                return choices[rng.nextInt(choices.length)];
            }
            case 4:
                return FUZZ_POOL[rng.nextInt(FUZZ_POOL.length)];
            default: {
                String[] choices = {"2026-01-05", "USD", "ACTIVE", "5000000.00", "100.50"};
                return choices[rng.nextInt(choices.length)];
            }
        }
    }

    @Test
    void test_fuzz_random_csv_inputs() {
        Random rng = new Random(20261218);
        for (int iteration = 0; iteration < 40; iteration++) {
            List<String> header = new ArrayList<>();
            for (String column : TRADE_HEADER) {
                if (rng.nextDouble() > 0.15) {
                    header.add(column);
                }
            }
            if (header.isEmpty()) {
                header.add("trade_id");
            }
            if (rng.nextDouble() < 0.2) {
                header.add("extra_col");
            }
            List<String> summaryHeader = new ArrayList<>();
            for (String column : SUMMARY_HEADER) {
                if (rng.nextDouble() > 0.15) {
                    summaryHeader.add(column);
                }
            }
            if (summaryHeader.isEmpty()) {
                summaryHeader.add("portfolio");
            }
            int nTrades = rng.nextInt(7);   // 0..6
            int nSummary = rng.nextInt(5);  // 0..4
            List<Map<String, Object>> trades = new ArrayList<>();
            for (int i = 0; i < nTrades; i++) {
                trades.add(randomCsvRow(rng, header));
            }
            List<Map<String, Object>> summary = new ArrayList<>();
            for (int i = 0; i < nSummary; i++) {
                summary.add(randomCsvRow(rng, summaryHeader));
            }
            ValidationResult result = runPair(trades, summary, header, summaryHeader);
            assertResultInvariants(result, nTrades, nSummary);
        }
    }

    @Test
    void test_fuzz_random_json_inputs() {
        Random rng = new Random(101);
        for (int iteration = 0; iteration < 30; iteration++) {
            List<String> header = new ArrayList<>();
            for (String column : TRADE_HEADER) {
                if (rng.nextDouble() > 0.15) {
                    header.add(column);
                }
            }
            List<String> summaryHeader = new ArrayList<>();
            for (String column : SUMMARY_HEADER) {
                if (rng.nextDouble() > 0.15) {
                    summaryHeader.add(column);
                }
            }
            int nTrades = rng.nextInt(6);   // 0..5
            int nSummary = rng.nextInt(4);  // 0..3
            List<Object> trades = new ArrayList<>();
            for (int i = 0; i < nTrades; i++) {
                Map<String, Object> row = new LinkedHashMap<>();
                for (String column : header) {
                    row.put(column, randomJsonValue(rng));
                }
                trades.add(row);
            }
            List<Object> summary = new ArrayList<>();
            for (int i = 0; i < nSummary; i++) {
                Map<String, Object> row = new LinkedHashMap<>();
                for (String column : summaryHeader) {
                    row.put(column, randomJsonValue(rng));
                }
                summary.add(row);
            }
            Path tradesPath = writeRaw("fuzz_trades.json", Json.pretty(trades));
            Path summaryPath = writeRaw("fuzz_summary.json", Json.pretty(summary));
            ValidationResult result = Validator.validate(
                    tradesPath.toString(), summaryPath.toString());
            assertResultInvariants(result, nTrades, nSummary);
        }
    }

    @Test
    void test_fuzz_never_emits_uncatalogued_or_malformed_findings() {
        // Targeted edge cases for numeric extremes and control characters.
        List<Map<String, Object>> edgeRows = List.of(
                buildTrade(1, "notional_amount", "1e30", "net_amount", "1e30"),
                buildTrade(2, "notional_amount", "0.0000001", "net_amount", "-0.0000001"),
                buildTrade(3, "notional_amount", "NaN", "net_amount", "Infinity"),
                buildTrade(4, "trade_date", "2026-02-30"),
                buildTrade(5, "currency", ""),
                buildTrade(6, "portfolio", "한글|파이프"),
                buildTrade(7, "status", "ACTIVE", "net_amount", "-9999999999.99"));
        List<Map<String, Object>> summary = List.of(map(
                "portfolio", "RATES-KRW",
                "currency", "KRW",
                "trade_count", "-2",
                "total_notional", "NaN",
                "total_net_amount", "1e30"));
        ValidationResult result = runPair(edgeRows, summary);
        assertResultInvariants(result, edgeRows.size(), summary.size());
    }
}
