package com.regcheck.json;

/** Raised when a JSON document cannot be parsed. */
public final class JsonParseException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public JsonParseException(String message) {
        super(message);
    }
}
