package com.regcheck.report;

import java.util.LinkedHashMap;
import java.util.Map;

/** Informational cross-check of an input file recorded in a report. */
public record InputFingerprintCheck(
        String dataset,
        String path,
        String status,
        String expectedSha256,
        String actualSha256) {

    public Map<String, Object> toDict() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("dataset", dataset);
        out.put("path", path);
        out.put("status", status);
        out.put("expected_sha256", expectedSha256);
        out.put("actual_sha256", actualSha256);
        return out;
    }
}
