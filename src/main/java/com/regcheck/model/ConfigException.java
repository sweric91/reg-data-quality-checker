package com.regcheck.model;

/** Raised when a configuration profile is malformed or inconsistent. */
public final class ConfigException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public ConfigException(String message) {
        super(message);
    }
}
