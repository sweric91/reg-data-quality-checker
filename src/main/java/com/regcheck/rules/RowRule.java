package com.regcheck.rules;

import com.regcheck.model.Finding;

import java.util.List;

/** A declarative row-level validation rule. */
public interface RowRule extends Rule {

    List<Finding> evaluate(RowContext context);
}
