package com.regcheck.model;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Fingerprint and shape of one loaded input dataset. */
public record DatasetMeta(
        String dataset,
        String path,
        String format,
        String sha256,
        long sizeBytes,
        int rowCount,
        List<String> columns) {

    public Map<String, Object> toDict() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("dataset", dataset);
        out.put("path", path);
        out.put("format", format);
        out.put("sha256", sha256);
        out.put("size_bytes", sizeBytes);
        out.put("row_count", rowCount);
        out.put("columns", new ArrayList<>(columns));
        return out;
    }
}
