package com.regcheck.rules;

import com.regcheck.model.Finding;

import java.util.List;

/** A declarative dataset-level validation rule (schema checks). */
public interface DatasetRule extends Rule {

    List<Finding> evaluate(DatasetContext context);
}
