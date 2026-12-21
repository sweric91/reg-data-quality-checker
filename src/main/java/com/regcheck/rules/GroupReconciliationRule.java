package com.regcheck.rules;

import com.regcheck.model.Decimals;
import com.regcheck.model.Finding;
import com.regcheck.model.NormalizedSummary;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.util.ArrayList;
import java.util.List;

/** Reconcile one (portfolio, currency) group: ledger vs summary. */
public final class GroupReconciliationRule implements ReconciliationRule {

    private static final List<String> RULE_IDS = List.of(
            "RECON_MISSING_IN_SUMMARY",
            "RECON_MISSING_IN_LEDGER",
            "RECON_COUNT_MISMATCH",
            "RECON_NOTIONAL_MISMATCH",
            "RECON_NET_MISMATCH");

    @Override
    public List<String> ruleIds() {
        return RULE_IDS;
    }

    @Override
    public GroupReconciliationResult evaluateGroup(GroupReconciliationContext context) {
        String portfolio = context.portfolio();
        String currency = context.currency();
        int ledgerCount = context.ledgerCount();
        BigDecimal ledgerNotional = context.ledgerNotional();
        BigDecimal ledgerNet = context.ledgerNet();
        NormalizedSummary summary = context.summary();
        String groupValue = portfolio + "/" + currency;

        BigInteger countDiff = null;
        BigDecimal notionalDiff = null;
        BigDecimal netDiff = null;
        if (summary != null) {
            countDiff = BigInteger.valueOf(ledgerCount).subtract(summary.tradeCount());
            notionalDiff = Decimals.subtract(ledgerNotional, summary.totalNotional());
            netDiff = Decimals.subtract(ledgerNet, summary.totalNetAmount());
        }

        if (summary == null) {
            Finding finding = RuleCatalog.makeFinding(
                    "RECON_MISSING_IN_SUMMARY",
                    "reconciliation",
                    "Ledger group portfolio='" + portfolio + "', currency='" + currency + "' "
                            + "(" + ledgerCount + " trade(s), total notional "
                            + Decimals.decStr(ledgerNotional) + ") "
                            + "has no corresponding row in the summary.",
                    null,
                    "portfolio,currency",
                    groupValue);
            return new GroupReconciliationResult(
                    "MISSING_IN_SUMMARY", List.of(finding), null, null, null);
        }

        if (!context.hasLedger()) {
            Finding finding = RuleCatalog.makeFinding(
                    "RECON_MISSING_IN_LEDGER",
                    "reconciliation",
                    "Summary row portfolio='" + portfolio + "', currency='" + currency + "' "
                            + "(row " + context.summaryRow() + ": " + summary.tradeCount()
                            + " trade(s), total notional "
                            + Decimals.decStr(summary.totalNotional())
                            + ") has no eligible trades in the ledger.",
                    null,
                    "portfolio,currency",
                    groupValue);
            return new GroupReconciliationResult(
                    "MISSING_IN_LEDGER", List.of(finding), countDiff, notionalDiff, netDiff);
        }

        List<Finding> findings = new ArrayList<>();
        BigDecimal tolerance = context.tolerance();
        if (countDiff.signum() != 0) {
            findings.add(RuleCatalog.makeFinding(
                    "RECON_COUNT_MISMATCH",
                    "reconciliation",
                    "portfolio='" + portfolio + "', currency='" + currency + "': ledger count "
                            + ledgerCount + " != summary trade_count " + summary.tradeCount()
                            + " (difference " + countDiff + ").",
                    null,
                    "trade_count",
                    groupValue));
        }
        if (Decimals.abs(notionalDiff).compareTo(tolerance) > 0) {
            findings.add(RuleCatalog.makeFinding(
                    "RECON_NOTIONAL_MISMATCH",
                    "reconciliation",
                    "portfolio='" + portfolio + "', currency='" + currency + "': ledger total "
                            + "notional " + Decimals.decStr(ledgerNotional) + " vs summary "
                            + Decimals.decStr(summary.totalNotional())
                            + " (difference " + Decimals.decStr(notionalDiff) + ", tolerance "
                            + Decimals.decStr(tolerance) + ").",
                    null,
                    "total_notional",
                    groupValue));
        }
        if (Decimals.abs(netDiff).compareTo(tolerance) > 0) {
            findings.add(RuleCatalog.makeFinding(
                    "RECON_NET_MISMATCH",
                    "reconciliation",
                    "portfolio='" + portfolio + "', currency='" + currency + "': ledger total "
                            + "net amount " + Decimals.decStr(ledgerNet) + " vs summary "
                            + Decimals.decStr(summary.totalNetAmount())
                            + " (difference " + Decimals.decStr(netDiff) + ", tolerance "
                            + Decimals.decStr(tolerance) + ").",
                    null,
                    "total_net_amount",
                    groupValue));
        }
        String status = findings.isEmpty() ? "MATCHED" : "MISMATCH";
        return new GroupReconciliationResult(status, findings, countDiff, notionalDiff, netDiff);
    }
}
