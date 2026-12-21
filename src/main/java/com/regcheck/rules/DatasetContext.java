package com.regcheck.rules;

import com.regcheck.model.LoadedDataset;
import com.regcheck.model.ValidationConfig;

/** Context handed to dataset-level rules (schema checks). */
public record DatasetContext(
        String dataset,
        LoadedDataset loaded,
        ValidationConfig config) {
}
