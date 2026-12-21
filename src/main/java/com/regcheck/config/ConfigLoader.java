package com.regcheck.config;

import com.regcheck.json.Json;
import com.regcheck.json.JsonParseException;
import com.regcheck.model.ConfigException;
import com.regcheck.model.ValidationConfig;
import com.regcheck.util.PosixPath;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

/**
 * External JSON configuration profiles ({@code --config}) for regcheck.
 *
 * <p>A profile is a flat JSON object whose keys mirror {@link ValidationConfig} /
 * the report's {@code parameters} block. Any subset of keys may be provided;
 * omitted keys keep their defaults, so {@code {}} is identical to running with no
 * profile at all (100% backwards compatible).
 */
public final class ConfigLoader {

    private ConfigLoader() {
    }

    /** Load and validate a JSON configuration profile from {@code pathText}. */
    public static ValidationConfig loadConfigFile(String pathText) {
        Path filePath = Path.of(pathText);
        if (!Files.isRegularFile(filePath)) {
            throw new ConfigException("configuration file not found: " + PosixPath.of(filePath));
        }
        String text;
        try {
            byte[] raw = Files.readAllBytes(filePath);
            text = Utf8.decode(raw);
        } catch (IOException ex) {
            throw new ConfigException("cannot read configuration file " + PosixPath.of(filePath)
                    + ": " + ex.getMessage());
        }
        Object payload;
        try {
            payload = Json.parse(text);
        } catch (JsonParseException ex) {
            throw new ConfigException("configuration file is not valid JSON: " + ex.getMessage());
        }
        if (!(payload instanceof java.util.Map<?, ?>)) {
            throw new ConfigException("configuration JSON must be an object");
        }
        return ValidationConfig.fromDict(payload);
    }

    /** Parse a configuration profile from an in-memory JSON string. */
    public static ValidationConfig parseConfigText(String text) {
        Object payload;
        try {
            payload = Json.parse(text);
        } catch (JsonParseException ex) {
            throw new ConfigException("configuration is not valid JSON: " + ex.getMessage());
        }
        if (!(payload instanceof java.util.Map<?, ?>)) {
            throw new ConfigException("configuration JSON must be an object");
        }
        return ValidationConfig.fromDict(payload);
    }

    /** UTF-8 (with optional BOM) text decoding shared by the config loader. */
    private static final class Utf8 {
        private Utf8() {
        }

        static String decode(byte[] raw) {
            // Reuse the dataset decoder semantics (strict UTF-8, BOM stripped).
            try {
                String text = java.nio.charset.StandardCharsets.UTF_8.newDecoder()
                        .onMalformedInput(java.nio.charset.CodingErrorAction.REPORT)
                        .onUnmappableCharacter(java.nio.charset.CodingErrorAction.REPORT)
                        .decode(java.nio.ByteBuffer.wrap(raw))
                        .toString();
                if (text.startsWith("\uFEFF")) {
                    text = text.substring(1);
                }
                return text;
            } catch (java.nio.charset.CharacterCodingException ex) {
                throw new ConfigException("cannot read configuration file: not valid UTF-8");
            }
        }
    }
}
