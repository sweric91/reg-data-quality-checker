package com.regcheck.model;

import java.util.List;
import java.util.Map;

/** A loaded input dataset: metadata, column list and raw rows. */
public record LoadedDataset(
        DatasetMeta meta,
        List<String> columns,
        List<Map<String, Object>> rows) {
}
