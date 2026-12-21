package com.regcheck.report;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Result of verifying an audit report's integrity hash. */
public record ReportVerification(
        String path,
        boolean valid,
        String storedSha256,
        String computedSha256,
        String reason,
        String schemaVersion,
        String tool,
        String overallStatus,
        List<InputFingerprintCheck> inputs) {

    public Map<String, Object> toDict() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("path", path);
        out.put("valid", valid);
        out.put("stored_sha256", storedSha256);
        out.put("computed_sha256", computedSha256);
        out.put("reason", reason);
        out.put("schema_version", schemaVersion);
        out.put("tool", tool);
        out.put("overall_status", overallStatus);
        List<Object> inputList = new ArrayList<>();
        for (InputFingerprintCheck check : inputs) {
            inputList.add(check.toDict());
        }
        out.put("inputs", inputList);
        return out;
    }
}
