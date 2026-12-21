package com.regcheck.model;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeSet;

/** Combined outcome of all validation layers and reconciliation. */
public final class ValidationResult {

    private final ValidationConfig config;
    private final List<DatasetMeta> datasets;
    private final List<Finding> findings;
    private final ReconciliationOutcome reconciliation;
    private final int rowsEvaluated;

    public ValidationResult(
            ValidationConfig config,
            List<DatasetMeta> datasets,
            List<Finding> findings,
            ReconciliationOutcome reconciliation,
            int rowsEvaluated) {
        this.config = config;
        this.datasets = List.copyOf(datasets);
        this.findings = List.copyOf(findings);
        this.reconciliation = reconciliation;
        this.rowsEvaluated = rowsEvaluated;
    }

    public ValidationConfig config() {
        return config;
    }

    public List<DatasetMeta> datasets() {
        return datasets;
    }

    public List<Finding> findings() {
        return findings;
    }

    public ReconciliationOutcome reconciliation() {
        return reconciliation;
    }

    public int rowsEvaluated() {
        return rowsEvaluated;
    }

    public int errorCount() {
        int count = 0;
        for (Finding finding : findings) {
            if ("ERROR".equals(finding.severity())) {
                count++;
            }
        }
        return count;
    }

    public int warningCount() {
        int count = 0;
        for (Finding finding : findings) {
            if ("WARNING".equals(finding.severity())) {
                count++;
            }
        }
        return count;
    }

    /** Sorted, unique ERROR row numbers per dataset. */
    public Map<String, List<Integer>> errorRows() {
        TreeSet<Integer> trades = new TreeSet<>();
        TreeSet<Integer> summary = new TreeSet<>();
        for (Finding finding : findings) {
            if (!"ERROR".equals(finding.severity()) || finding.row() == null) {
                continue;
            }
            if ("trades".equals(finding.dataset())) {
                trades.add(finding.row());
            } else if ("summary".equals(finding.dataset())) {
                summary.add(finding.row());
            }
        }
        Map<String, List<Integer>> out = new LinkedHashMap<>();
        out.put("trades", new ArrayList<>(trades));
        out.put("summary", new ArrayList<>(summary));
        return out;
    }

    public String status() {
        if (errorCount() > 0) {
            return "FAIL";
        }
        if (warningCount() > 0) {
            return "PASS_WITH_WARNINGS";
        }
        return "PASS";
    }
}
