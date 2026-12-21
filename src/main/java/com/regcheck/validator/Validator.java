package com.regcheck.validator;

import com.regcheck.model.DatasetMeta;
import com.regcheck.model.Decimals;
import com.regcheck.model.Finding;
import com.regcheck.model.LoadedDataset;
import com.regcheck.model.NormalizedSummary;
import com.regcheck.model.NormalizedTrade;
import com.regcheck.model.ReconciliationOutcome;
import com.regcheck.model.ValidationConfig;
import com.regcheck.model.ValidationResult;
import com.regcheck.model.Values;
import com.regcheck.rules.DatasetContext;
import com.regcheck.rules.DatasetRule;
import com.regcheck.rules.GroupReconciliationContext;
import com.regcheck.rules.GroupReconciliationResult;
import com.regcheck.rules.ReconciliationRule;
import com.regcheck.rules.RowContext;
import com.regcheck.rules.RowRule;
import com.regcheck.rules.RuleRegistries;
import com.regcheck.rules.SharedState;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;

/**
 * Validation engine for regulatory reporting datasets.
 *
 * <p>Three validation layers are applied to a ledger ({@code trades}) and its
 * aggregated report ({@code summary}):
 * <ol>
 *   <li>Schema validation - required columns / required fields.</li>
 *   <li>Type, domain &amp; threshold validation - dates, decimals, integers, currency
 *       codes, instrument types, statuses, plus threshold / range checks on amounts
 *       and dates.</li>
 *   <li>Reconciliation - the ledger is aggregated per (portfolio, currency) and
 *       compared against the summary report within a configured tolerance.</li>
 * </ol>
 *
 * <p>The individual checks are declared as rule objects in
 * {@code com.regcheck.rules}; this class orchestrates loading, rule evaluation,
 * aggregation and result assembly.
 *
 * <p>All checks are deterministic and side-effect free: the same inputs and
 * configuration always produce the same findings, in the same order. All monetary
 * arithmetic uses the exact-decimal working context ({@link Decimals#CONTEXT}).
 */
public final class Validator {

    private static final Map<String, Integer> DATASET_RANK = Map.of(
            "trades", 0,
            "summary", 1,
            "reconciliation", 2);

    private Validator() {
    }

    // ------------------------------------------------------------------
    // Result holders
    // ------------------------------------------------------------------

    /** An eligible ledger row (no ERROR finding) and its normalized trade. */
    public record EligibleTrade(int row, NormalizedTrade trade) {
    }

    /** An eligible summary row (no ERROR finding) and its normalized summary. */
    public record EligibleSummary(int row, NormalizedSummary summary) {
    }

    public record TradeValidation(
            List<Finding> findings,
            List<EligibleTrade> eligible,
            Set<Integer> errorRows) {
    }

    public record SummaryValidation(
            List<Finding> findings,
            List<EligibleSummary> eligible,
            Set<Integer> errorRows) {
    }

    private record GroupKey(String portfolio, String currency)
            implements Comparable<GroupKey> {
        @Override
        public int compareTo(GroupKey other) {
            int c = portfolio.compareTo(other.portfolio);
            return c != 0 ? c : currency.compareTo(other.currency);
        }
    }

    private static final class LedgerBucket {
        int count;
        BigDecimal notional = Decimals.ZERO;
        BigDecimal net = Decimals.ZERO;
    }

    // ------------------------------------------------------------------
    // Row normalization helpers
    // ------------------------------------------------------------------

    private static NormalizedTrade buildNormalizedTrade(
            Map<String, Object> values, ValidationConfig config) {
        LocalDate tradeDate = Values.parseDate(values.get("trade_date"));
        BigDecimal notional = Values.parseDecimal(values.get("notional_amount"));
        BigDecimal netAmount = Values.parseDecimal(values.get("net_amount"));
        return new NormalizedTrade(
                orEmpty(Values.cleanStr(values.get("trade_id"))),
                tradeDate != null ? tradeDate : config.dateFrom(),
                orEmpty(Values.cleanStr(values.get("portfolio"))),
                orEmpty(Values.cleanStr(values.get("instrument_type"))),
                orEmpty(Values.cleanStr(values.get("currency"))),
                notional != null ? notional : Decimals.ZERO,
                netAmount != null ? netAmount : Decimals.ZERO,
                orEmpty(Values.cleanStr(values.get("counterparty_id"))),
                orEmpty(Values.cleanStr(values.get("status"))));
    }

    private static NormalizedSummary buildNormalizedSummary(Map<String, Object> values) {
        BigInteger tradeCount = Values.parseInt(values.get("trade_count"));
        BigDecimal totalNotional = Values.parseDecimal(values.get("total_notional"));
        BigDecimal totalNet = Values.parseDecimal(values.get("total_net_amount"));
        return new NormalizedSummary(
                orEmpty(Values.cleanStr(values.get("portfolio"))),
                orEmpty(Values.cleanStr(values.get("currency"))),
                tradeCount != null ? tradeCount : BigInteger.ZERO,
                totalNotional != null ? totalNotional : Decimals.ZERO,
                totalNet != null ? totalNet : Decimals.ZERO);
    }

    private static String orEmpty(String value) {
        return value == null ? "" : value;
    }

    // ------------------------------------------------------------------
    // Trades validation
    // ------------------------------------------------------------------

    /**
     * Validate the trade-level ledger dataset.
     *
     * <p>Eligible rows are those with no ERROR-level finding; they are the only rows
     * used for reconciliation so a malformed row cannot silently distort totals.
     */
    public static TradeValidation validateTrades(LoadedDataset loaded, ValidationConfig config) {
        List<Finding> findings = new ArrayList<>();
        for (DatasetRule rule : RuleRegistries.TRADE_DATASET_RULES) {
            findings.addAll(rule.evaluate(new DatasetContext("trades", loaded, config)));
        }

        List<EligibleTrade> eligible = new ArrayList<>();
        Set<Integer> errorRows = new TreeSet<>();
        SharedState shared = new SharedState();
        Set<String> columns = new HashSet<>(loaded.columns());

        int idx = 0;
        for (Map<String, Object> row : loaded.rows()) {
            idx++;
            RowContext context = new RowContext("trades", idx, row, columns, config, shared);
            for (RowRule rule : RuleRegistries.TRADE_ROW_RULES) {
                context.findings().addAll(rule.evaluate(context));
            }
            findings.addAll(context.findings());
            if (context.hasError()) {
                errorRows.add(idx);
                continue;
            }
            eligible.add(new EligibleTrade(idx, buildNormalizedTrade(context.values(), config)));
        }
        return new TradeValidation(findings, eligible, errorRows);
    }

    // ------------------------------------------------------------------
    // Summary validation
    // ------------------------------------------------------------------

    /** Validate the aggregated summary dataset. */
    public static SummaryValidation validateSummary(LoadedDataset loaded, ValidationConfig config) {
        List<Finding> findings = new ArrayList<>();
        for (DatasetRule rule : RuleRegistries.SUMMARY_DATASET_RULES) {
            findings.addAll(rule.evaluate(new DatasetContext("summary", loaded, config)));
        }

        List<EligibleSummary> eligible = new ArrayList<>();
        Set<Integer> errorRows = new TreeSet<>();
        SharedState shared = new SharedState();
        Set<String> columns = new HashSet<>(loaded.columns());

        int idx = 0;
        for (Map<String, Object> row : loaded.rows()) {
            idx++;
            RowContext context = new RowContext("summary", idx, row, columns, config, shared);
            for (RowRule rule : RuleRegistries.SUMMARY_ROW_RULES) {
                context.findings().addAll(rule.evaluate(context));
            }
            findings.addAll(context.findings());
            if (context.hasError()) {
                errorRows.add(idx);
                continue;
            }
            eligible.add(new EligibleSummary(idx, buildNormalizedSummary(context.values())));
        }
        return new SummaryValidation(findings, eligible, errorRows);
    }

    // ------------------------------------------------------------------
    // Reconciliation
    // ------------------------------------------------------------------

    public record ReconcileOutcome(List<Finding> findings, ReconciliationOutcome outcome) {
    }

    /**
     * Aggregate eligible ledger trades and reconcile against the summary.
     *
     * <p>Aggregation is a single pass over the ledger (hash-map keyed by
     * {@code (portfolio, currency)}) plus a single pass over the summary: O(N + M) time
     * for aggregation and O(K) working memory for K groups. Sorting the group keys for
     * deterministic output adds O(K log K).
     */
    public static ReconcileOutcome reconcile(
            List<EligibleTrade> trades,
            List<EligibleSummary> summary,
            ValidationConfig config,
            int totalTradeRows,
            Set<Integer> excludedErrorRows) {
        List<Finding> findings = new ArrayList<>();
        BigDecimal tolerance = config.reconciliationTolerance();

        Map<GroupKey, LedgerBucket> ledger = new LinkedHashMap<>();
        int excludedStatusCount = 0;
        for (EligibleTrade eligible : trades) {
            NormalizedTrade trade = eligible.trade();
            if (config.excludedStatuses().contains(trade.status())) {
                excludedStatusCount++;
                continue;
            }
            GroupKey key = new GroupKey(trade.portfolio(), trade.currency());
            LedgerBucket bucket = ledger.computeIfAbsent(key, k -> new LedgerBucket());
            bucket.count++;
            bucket.notional = Decimals.add(bucket.notional, trade.notionalAmount());
            bucket.net = Decimals.add(bucket.net, trade.netAmount());
        }

        Map<GroupKey, NormalizedSummary> reported = new LinkedHashMap<>();
        Map<GroupKey, Integer> summaryRowByKey = new LinkedHashMap<>();
        for (EligibleSummary eligible : summary) {
            NormalizedSummary item = eligible.summary();
            GroupKey key = new GroupKey(item.portfolio(), item.currency());
            reported.put(key, item);
            summaryRowByKey.put(key, eligible.row());
        }

        TreeSet<GroupKey> allKeys = new TreeSet<>();
        allKeys.addAll(ledger.keySet());
        allKeys.addAll(reported.keySet());

        List<Map<String, Object>> groups = new ArrayList<>();
        int matched = 0;
        ReconciliationRule rule = RuleRegistries.RECONCILIATION_RULES.get(0);

        for (GroupKey key : allKeys) {
            String portfolio = key.portfolio();
            String currency = key.currency();
            boolean hasLedger = ledger.containsKey(key);
            boolean hasSummary = reported.containsKey(key);
            LedgerBucket bucket = ledger.get(key);

            int ledgerCount = hasLedger ? bucket.count : 0;
            BigDecimal ledgerNotional = hasLedger ? bucket.notional : Decimals.ZERO;
            BigDecimal ledgerNet = hasLedger ? bucket.net : Decimals.ZERO;

            NormalizedSummary summaryItem = reported.get(key);
            GroupReconciliationResult groupOutcome = rule.evaluateGroup(
                    new GroupReconciliationContext(
                            portfolio,
                            currency,
                            hasLedger,
                            ledgerCount,
                            ledgerNotional,
                            ledgerNet,
                            summaryItem,
                            summaryRowByKey.get(key),
                            tolerance));
            findings.addAll(groupOutcome.findings());
            if ("MATCHED".equals(groupOutcome.status())) {
                matched++;
            }

            BigInteger summaryCount = null;
            BigDecimal summaryNotional = null;
            BigDecimal summaryNet = null;
            if (summaryItem != null) {
                summaryCount = summaryItem.tradeCount();
                summaryNotional = summaryItem.totalNotional();
                summaryNet = summaryItem.totalNetAmount();
            }

            Map<String, Object> group = new LinkedHashMap<>();
            group.put("portfolio", portfolio);
            group.put("currency", currency);
            group.put("ledger_trade_count", ledgerCount);
            group.put("summary_trade_count", summaryCount);
            group.put("count_diff", groupOutcome.countDiff());
            group.put("ledger_total_notional", Decimals.decStr(ledgerNotional));
            group.put("summary_total_notional",
                    summaryNotional != null ? Decimals.decStr(summaryNotional) : null);
            group.put("notional_diff",
                    groupOutcome.notionalDiff() != null
                            ? Decimals.decStr(groupOutcome.notionalDiff()) : null);
            group.put("ledger_total_net_amount", Decimals.decStr(ledgerNet));
            group.put("summary_total_net_amount",
                    summaryNet != null ? Decimals.decStr(summaryNet) : null);
            group.put("net_diff",
                    groupOutcome.netDiff() != null ? Decimals.decStr(groupOutcome.netDiff()) : null);
            group.put("status", groupOutcome.status());
            groups.add(group);
        }

        int ledgerCount = 0;
        BigDecimal ledgerNotional = Decimals.ZERO;
        BigDecimal ledgerNet = Decimals.ZERO;
        for (LedgerBucket bucket : ledger.values()) {
            ledgerCount += bucket.count;
            ledgerNotional = Decimals.add(ledgerNotional, bucket.notional);
            ledgerNet = Decimals.add(ledgerNet, bucket.net);
        }
        BigInteger summaryCount = BigInteger.ZERO;
        BigDecimal summaryNotional = Decimals.ZERO;
        BigDecimal summaryNet = Decimals.ZERO;
        for (NormalizedSummary item : reported.values()) {
            summaryCount = summaryCount.add(item.tradeCount());
            summaryNotional = Decimals.add(summaryNotional, item.totalNotional());
            summaryNet = Decimals.add(summaryNet, item.totalNetAmount());
        }

        Map<String, Object> totals = new LinkedHashMap<>();
        totals.put("trade_rows_total", totalTradeRows);
        totals.put("trade_rows_excluded_error", new HashSet<>(excludedErrorRows).size());
        totals.put("trade_rows_excluded_status", excludedStatusCount);
        totals.put("ledger_trade_count", ledgerCount);
        totals.put("summary_trade_count", summaryCount);
        totals.put("count_difference", BigInteger.valueOf(ledgerCount).subtract(summaryCount));
        totals.put("ledger_total_notional", Decimals.decStr(ledgerNotional));
        totals.put("summary_total_notional", Decimals.decStr(summaryNotional));
        totals.put("notional_difference", Decimals.decStr(Decimals.subtract(ledgerNotional, summaryNotional)));
        totals.put("ledger_total_net_amount", Decimals.decStr(ledgerNet));
        totals.put("summary_total_net_amount", Decimals.decStr(summaryNet));
        totals.put("net_difference", Decimals.decStr(Decimals.subtract(ledgerNet, summaryNet)));
        totals.put("ledger_groups", ledger.size());
        totals.put("summary_groups", reported.size());
        totals.put("matched_groups", matched);
        totals.put("mismatched_groups", groups.size() - matched);

        boolean anyError = false;
        for (Finding finding : findings) {
            if ("ERROR".equals(finding.severity())) {
                anyError = true;
                break;
            }
        }
        String status = anyError ? "FAIL" : "PASS";
        ReconciliationOutcome outcome = new ReconciliationOutcome(
                status, Decimals.decStr(tolerance), totals, groups);
        return new ReconcileOutcome(findings, outcome);
    }

    // ------------------------------------------------------------------
    // Entry point
    // ------------------------------------------------------------------

    private static List<Finding> sortFindings(List<Finding> findings) {
        Comparator<Finding> comparator = Comparator
                .comparingInt((Finding f) -> DATASET_RANK.getOrDefault(f.dataset(), 9))
                .thenComparingInt(f -> f.row() == null ? 0 : f.row())
                .thenComparing(Finding::rule)
                .thenComparing(f -> f.field() == null ? "" : f.field());
        List<Finding> sorted = new ArrayList<>(findings);
        sorted.sort(comparator);
        return sorted;
    }

    /** Run all validation layers and return the combined result. */
    public static ValidationResult validate(String tradesPath, String summaryPath) {
        return validate(tradesPath, summaryPath, null);
    }

    public static ValidationResult validate(
            String tradesPath, String summaryPath, ValidationConfig config) {
        ValidationConfig effective = config != null ? config : new ValidationConfig();
        LoadedDataset tradesLoaded = DatasetLoader.loadDataset(tradesPath, "trades");
        LoadedDataset summaryLoaded = DatasetLoader.loadDataset(summaryPath, "summary");

        TradeValidation tradeResult = validateTrades(tradesLoaded, effective);
        SummaryValidation summaryResult = validateSummary(summaryLoaded, effective);
        ReconcileOutcome reconcileResult = reconcile(
                tradeResult.eligible(),
                summaryResult.eligible(),
                effective,
                tradesLoaded.meta().rowCount(),
                tradeResult.errorRows());

        List<Finding> combined = new ArrayList<>();
        combined.addAll(tradeResult.findings());
        combined.addAll(summaryResult.findings());
        combined.addAll(reconcileResult.findings());
        List<Finding> findings = sortFindings(combined);

        List<DatasetMeta> datasets = List.of(tradesLoaded.meta(), summaryLoaded.meta());
        int rowsEvaluated = tradesLoaded.meta().rowCount() + summaryLoaded.meta().rowCount();
        return new ValidationResult(
                effective, datasets, findings, reconcileResult.outcome(), rowsEvaluated);
    }
}
