package com.regcheck.rules;

import java.util.List;

/** Common contract for declarative validation rules. */
public interface Rule {

    /** Catalog rule ids this rule can emit. */
    List<String> ruleIds();
}
