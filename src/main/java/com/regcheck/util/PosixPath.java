package com.regcheck.util;

import java.nio.file.Path;
import java.util.ArrayDeque;
import java.util.Deque;

/** Path rendering helper: forward-slash, dot-segment-free path strings. */
public final class PosixPath {

    private PosixPath() {
    }

    /** Render a {@link Path} the way Python's {@code Path.as_posix()} does. */
    public static String of(Path path) {
        return normalize(path.toString());
    }

    /** Normalize a path string to forward slashes, dropping "." and empty segments. */
    public static String normalize(String raw) {
        if (raw == null || raw.isEmpty()) {
            return ".";
        }
        String unified = raw.replace('\\', '/');
        boolean absolute = unified.startsWith("/");
        Deque<String> parts = new ArrayDeque<>();
        for (String part : unified.split("/")) {
            if (part.isEmpty() || part.equals(".")) {
                continue;
            }
            parts.addLast(part);
        }
        String joined = String.join("/", parts);
        if (absolute) {
            return "/" + joined;
        }
        return joined.isEmpty() ? "." : joined;
    }
}
