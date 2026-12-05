"""
RunProof Comparator
--------------------
Two responsibilities:

1. Existing-Files Check
   When a project is verified, RunProof walks the uploaded project and
   checks whether each file already exists — by exact content (SHA-256) or
   just by filename — inside the reference codebases bundled with this
   RunProof package. This flags direct reuse/duplication of RunProof's own
   files specifically.

2. Category Comparison ("what kind of project is this, and how does it
   stack up against existing implementations of that kind?")
   RunProof reads the uploaded project's source, detects what *category*
   of software it looks like (face recognition, login system, chatbot,
   e-commerce, to-do app, file upload service, weather app, URL shortener,
   etc.), and compares it against a checklist of features that existing,
   real-world implementations of that category typically include. This is
   NOT a comparison against RunProof's own code — it adapts to whatever
   the uploaded project actually is.
"""

from pathlib import Path
import hashlib, re, difflib

IGNORED_DIRS = {".git", "__pycache__", ".venv", "node_modules", ".runproof", "data"}
IGNORED_SUFFIXES = {".pyc", ".zip"}
MAX_TEXT_BYTES = 300_000
MAX_FILES_TO_DIFF = 30
MAX_DIFF_LINES = 60
MAX_CATEGORY_SCAN_FILES = 200
MAX_CATEGORY_SCAN_BYTES = 1_000_000

SECRET_PATTERN = re.compile(r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"]{4,}['\"]")
FUNC_PATTERN = re.compile(r"^\s*(def |function |void |public |private |static |func )")
CLASS_PATTERN = re.compile(r"^\s*(class |interface )")
COMMENT_PATTERN = re.compile(r"^\s*(#|//|/\*|\*|<!--)")
TODO_PATTERN = re.compile(r"(?i)\b(TODO|FIXME|HACK)\b")
TRY_PATTERN = re.compile(r"\b(try|except|catch|finally)\b")


def _iter_files(root: Path):
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if any(part in IGNORED_DIRS for part in p.parts):
            continue
        if p.suffix in IGNORED_SUFFIXES:
            continue
        yield p


def _hash_file(path: Path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _read_text_lines(path: Path):
    """Returns a list of lines for small text files, or None for binary/oversized/missing files."""
    try:
        if not path.exists() or path.stat().st_size > MAX_TEXT_BYTES:
            return None
        raw = path.read_bytes()
        if b"\x00" in raw:
            return None
        return raw.decode("utf-8", errors="strict").splitlines()
    except (UnicodeDecodeError, OSError):
        return None


def _code_metrics(lines):
    metrics = {
        "lines": len(lines),
        "blank_lines": sum(1 for l in lines if not l.strip()),
        "functions": sum(1 for l in lines if FUNC_PATTERN.match(l)),
        "classes": sum(1 for l in lines if CLASS_PATTERN.match(l)),
        "comments": sum(1 for l in lines if COMMENT_PATTERN.match(l)),
        "todo_markers": sum(1 for l in lines if TODO_PATTERN.search(l)),
        "error_handling": sum(1 for l in lines if TRY_PATTERN.search(l)),
        "possible_hardcoded_secrets": sum(1 for l in lines if SECRET_PATTERN.search(l)),
    }
    return metrics


def _heuristic_notes(uploaded_m, existing_m):
    """Compares two metric dicts and returns plain-English pros/cons for the uploaded file vs the existing file."""
    uploaded_pros, existing_pros = [], []

    if uploaded_m["error_handling"] > existing_m["error_handling"]:
        uploaded_pros.append(f"Adds more error handling ({uploaded_m['error_handling']} try/except/catch blocks vs {existing_m['error_handling']} in the existing file).")
    elif existing_m["error_handling"] > uploaded_m["error_handling"]:
        existing_pros.append(f"Has more error handling ({existing_m['error_handling']} try/except/catch blocks vs {uploaded_m['error_handling']} in the uploaded file).")

    if uploaded_m["comments"] > existing_m["comments"]:
        uploaded_pros.append(f"Includes more comments/documentation ({uploaded_m['comments']} lines vs {existing_m['comments']}).")
    elif existing_m["comments"] > uploaded_m["comments"]:
        existing_pros.append(f"Includes more comments/documentation ({existing_m['comments']} lines vs {uploaded_m['comments']}).")

    if uploaded_m["functions"] + uploaded_m["classes"] > existing_m["functions"] + existing_m["classes"]:
        uploaded_pros.append(f"More modular — defines {uploaded_m['functions']} function(s)/{uploaded_m['classes']} class(es) vs {existing_m['functions']}/{existing_m['classes']} in the existing file.")
    elif existing_m["functions"] + existing_m["classes"] > uploaded_m["functions"] + uploaded_m["classes"]:
        existing_pros.append(f"More modular — defines {existing_m['functions']} function(s)/{existing_m['classes']} class(es) vs {uploaded_m['functions']}/{uploaded_m['classes']} in the uploaded file.")

    if uploaded_m["todo_markers"] < existing_m["todo_markers"]:
        uploaded_pros.append(f"Fewer unfinished TODO/FIXME markers ({uploaded_m['todo_markers']} vs {existing_m['todo_markers']}).")
    elif existing_m["todo_markers"] < uploaded_m["todo_markers"]:
        existing_pros.append(f"Fewer unfinished TODO/FIXME markers ({existing_m['todo_markers']} vs {uploaded_m['todo_markers']}).")

    uploaded_cons, existing_cons = [], []
    if uploaded_m["possible_hardcoded_secrets"] > 0:
        uploaded_cons.append(f"Contains {uploaded_m['possible_hardcoded_secrets']} line(s) that look like hardcoded secrets/passwords/API keys — a security risk not present in the existing file.")
    if existing_m["possible_hardcoded_secrets"] > 0:
        existing_cons.append(f"Contains {existing_m['possible_hardcoded_secrets']} line(s) that look like hardcoded secrets/passwords/API keys.")

    size_diff = uploaded_m["lines"] - existing_m["lines"]
    if abs(size_diff) >= max(5, int(0.2 * max(existing_m["lines"], 1))):
        if size_diff > 0:
            uploaded_cons.append(f"Is noticeably longer than the existing file ({uploaded_m['lines']} vs {existing_m['lines']} lines) — could mean more functionality, or just more code to maintain.")
        else:
            existing_cons.append(f"Is noticeably longer than the uploaded file ({existing_m['lines']} vs {uploaded_m['lines']} lines) — could mean more functionality, or just more code to maintain.")

    if not uploaded_pros and not existing_pros and not uploaded_cons and not existing_cons:
        uploaded_pros.append("No meaningful structural differences were detected versus the existing file beyond the raw text content.")

    return {
        "uploaded_advantages": uploaded_pros,
        "existing_advantages": existing_pros,
        "uploaded_disadvantages": uploaded_cons,
        "existing_disadvantages": existing_cons,
    }


def _unified_diff(uploaded_lines, existing_lines, uploaded_label, existing_label):
    diff = list(difflib.unified_diff(
        existing_lines, uploaded_lines,
        fromfile=existing_label, tofile=uploaded_label,
        lineterm="", n=1
    ))
    truncated = len(diff) > MAX_DIFF_LINES
    return {"lines": diff[:MAX_DIFF_LINES], "truncated": truncated, "total_diff_lines": len(diff)}


def build_file_comparison(uploaded_path: Path, existing_abs_path: Path, uploaded_rel: str, existing_rel: str):
    """
    Builds a per-file comparison object: metrics for both files, a unified
    diff, and plain-English advantages/disadvantages of the uploaded file
    versus the matched existing file.
    """
    uploaded_lines = _read_text_lines(uploaded_path)
    existing_lines = _read_text_lines(existing_abs_path)

    if uploaded_lines is None or existing_lines is None:
        return {
            "comparable_as_text": False,
            "note": "One or both files are binary or too large to diff as text; only the hash/name match above applies."
        }

    uploaded_m = _code_metrics(uploaded_lines)
    existing_m = _code_metrics(existing_lines)
    notes = _heuristic_notes(uploaded_m, existing_m)
    diff = _unified_diff(uploaded_lines, existing_lines, uploaded_rel, existing_rel)

    return {
        "comparable_as_text": True,
        "uploaded_file": uploaded_rel,
        "existing_file": existing_rel,
        "uploaded_metrics": uploaded_m,
        "existing_metrics": existing_m,
        "diff": diff,
        **notes
    }


def build_reference_index(base_dir: Path):
    """
    Builds { label: { filename: [hash, ...] } } and
           { label: { hash: relpath } }
    for every reference codebase bundled with this RunProof package.
    """
    references = {
        "RunProof V4 (Ours)": [base_dir / "backend", base_dir / "frontend"],
        "RunProof FullStack Pro (Existing)": [base_dir / "legacy_fullstack_pro"],
    }
    index = {}
    for label, roots in references.items():
        by_name = {}
        by_hash = {}
        for root in roots:
            if not root.exists():
                continue
            for p in _iter_files(root):
                digest = _hash_file(p)
                if digest is None:
                    continue
                rel = str(p.relative_to(base_dir)).replace("\\", "/")
                by_name.setdefault(p.name, []).append((rel, digest))
                by_hash[digest] = rel
        index[label] = {"by_name": by_name, "by_hash": by_hash}
    return index


def check_existing_files(project_path: str, base_dir: Path, max_files: int = 500):
    """
    Walks the uploaded/target project and, for each file, reports whether
    it already exists in one of the bundled reference codebases. For files
    that share a name with an existing file but differ in content, this
    also builds a text diff plus plain-English advantages/disadvantages of
    the uploaded version versus the existing version.
    """
    reference_index = build_reference_index(base_dir)
    root = Path(project_path).resolve()

    files_checked = []
    exact_matches = 0
    name_only_matches = 0
    new_files = 0
    diffed_count = 0

    all_files = [p for p in _iter_files(root)]
    truncated = len(all_files) > max_files
    for p in all_files[:max_files]:
        digest = _hash_file(p)
        rel = str(p.relative_to(root)).replace("\\", "/")
        matched_label, match_kind, matched_path = None, "new", None

        for label, idx in reference_index.items():
            if digest and digest in idx["by_hash"]:
                matched_label, match_kind, matched_path = label, "exact_match", idx["by_hash"][digest]
                break

        if match_kind == "new":
            for label, idx in reference_index.items():
                if p.name in idx["by_name"]:
                    matched_label = label
                    match_kind = "name_only_match"
                    matched_path = idx["by_name"][p.name][0][0]
                    break

        entry = {
            "file": rel,
            "status": match_kind,
            "matched_in": matched_label,
            "matched_path": matched_path
        }

        if match_kind == "exact_match":
            exact_matches += 1
            entry["comparison"] = {
                "comparable_as_text": True,
                "identical": True,
                "note": "This uploaded file is byte-for-byte identical to the existing file — there is nothing to compare."
            }
        elif match_kind == "name_only_match":
            name_only_matches += 1
            if diffed_count < MAX_FILES_TO_DIFF:
                entry["comparison"] = build_file_comparison(p, base_dir / matched_path, rel, matched_path)
                diffed_count += 1
            else:
                entry["comparison"] = {"comparable_as_text": False, "note": "Diff skipped — comparison limit reached for this scan."}
        else:
            new_files += 1

        files_checked.append(entry)

    total = len(files_checked)
    existing_found = exact_matches > 0 or name_only_matches > 0
    return {
        "total_files_scanned": total,
        "truncated": truncated,
        "exact_matches": exact_matches,
        "name_only_matches": name_only_matches,
        "new_files": new_files,
        "existing_files_found": existing_found,
        "match_percentage": round(((exact_matches + name_only_matches) / total) * 100, 1) if total else 0.0,
        "summary": (
            f"{exact_matches} file(s) are byte-for-byte identical to files already present in RunProof's "
            f"bundled reference codebases, and {name_only_matches} more share a filename with an existing "
            f"file but differ in content. {new_files} file(s) were not found in either reference codebase."
            if existing_found else
            "No files in this project matched files already present in RunProof's bundled reference "
            "codebases (checked by content hash and by filename)."
        ),
        "files": files_checked
    }


# ---------------------------------------------------------------------------
# Category detection + "how does this compare to existing implementations
# of this kind of project" checklist comparison.
# ---------------------------------------------------------------------------

CATEGORY_REGISTRY = [
    {
        "id": "face_recognition",
        "name": "Face Recognition / Face Scanner",
        "existing_reference": "typical existing face-recognition/face-scanner systems (e.g. OpenCV, dlib, face_recognition, MTCNN or FaceNet-based implementations)",
        "detect_keywords": ["face", "facial", "opencv", "cv2", "dlib", "facenet", "haarcascade",
                             "face_recognition", "deepface", "mediapipe", "landmark", "embedding", "liveness"],
        "features": [
            {"id": "face_detection", "label": "Face detection step (locating a face in the frame/image)",
             "patterns": [r"haarcascade", r"cascadeclassifier", r"detectmultiscale", r"mtcnn", r"face.?detect"]},
            {"id": "face_encoding", "label": "Face encoding/embedding generation for comparison",
             "patterns": [r"encoding", r"embedding", r"face_encodings", r"getembedding", r"facenet"]},
            {"id": "liveness", "label": "Liveness/anti-spoofing check (to reject photos or video replays)",
             "patterns": [r"liveness", r"anti.?spoof", r"blink", r"spoof"]},
            {"id": "matching_threshold", "label": "Similarity/distance threshold used for match decisions",
             "patterns": [r"threshold", r"cosine", r"euclidean", r"compare_faces", r"distance"]},
            {"id": "confidence_score", "label": "Confidence/match score exposed to the caller",
             "patterns": [r"confidence", r"match_score", r"probability"]},
            {"id": "no_face_handling", "label": "Explicit handling when no face is detected",
             "patterns": [r"no face", r"not detected", r"face not found", r"len\(faces\)\s*==\s*0"]},
            {"id": "secure_storage", "label": "Encrypted/hashed storage of face data rather than raw images",
             "patterns": [r"encrypt", r"hashlib", r"fernet", r"aes"]},
            {"id": "scan_logging", "label": "Logging/audit trail of scan attempts",
             "patterns": [r"logging\.", r"logger\.", r"audit"]},
        ]
    },
    {
        "id": "authentication",
        "name": "Login / Authentication System",
        "existing_reference": "typical existing authentication systems (session or JWT based login/signup flows)",
        "detect_keywords": ["login", "signup", "password", "authenticate", "session", "jwt", "auth"],
        "features": [
            {"id": "password_hashing", "label": "Password hashing rather than plaintext storage",
             "patterns": [r"bcrypt", r"scrypt", r"pbkdf2", r"generate_password_hash", r"hashlib\.sha"]},
            {"id": "rate_limiting", "label": "Rate limiting or lockout on repeated failed login attempts",
             "patterns": [r"rate.?limit", r"lockout", r"max.?attempts", r"too many attempts"]},
            {"id": "session_expiry", "label": "Session/token expiry",
             "patterns": [r"expire", r"exp['\"]?\s*[:=]", r"ttl", r"max_age"]},
            {"id": "mfa", "label": "Multi-factor authentication (OTP/2FA)",
             "patterns": [r"\botp\b", r"2fa", r"mfa", r"verification code"]},
            {"id": "input_validation", "label": "Input validation/sanitization on submitted credentials",
             "patterns": [r"validate", r"sanitize", r"escape\("]},
            {"id": "secure_cookies", "label": "Secure/HttpOnly cookie flags on session cookies",
             "patterns": [r"httponly", r"secure\s*=\s*true", r"samesite"]},
        ]
    },
    {
        "id": "chatbot",
        "name": "Chatbot / Conversational Assistant",
        "existing_reference": "typical existing chatbot/conversational-assistant systems",
        "detect_keywords": ["chatbot", "intent", "nlp", "dialogflow", "rasa", "chat", "assistant", "gpt"],
        "features": [
            {"id": "intent_classification", "label": "Intent classification/matching logic",
             "patterns": [r"intent", r"classify"]},
            {"id": "context_memory", "label": "Conversation context/history tracking across turns",
             "patterns": [r"context", r"history", r"session\[", r"conversation"]},
            {"id": "fallback_response", "label": "Fallback/default response for unrecognized input",
             "patterns": [r"fallback", r"default response", r"i.?don.?t understand", r"unknown intent"]},
            {"id": "conversation_logging", "label": "Logging of conversations for review/debugging",
             "patterns": [r"logging\.", r"logger\.", r"log\("]},
            {"id": "abuse_protection", "label": "Rate limiting or abuse protection on the chat endpoint",
             "patterns": [r"rate.?limit", r"throttle"]},
        ]
    },
    {
        "id": "ecommerce",
        "name": "E-commerce / Shopping Cart",
        "existing_reference": "typical existing e-commerce/shopping-cart systems",
        "detect_keywords": ["cart", "checkout", "product", "order", "payment", "inventory", "price"],
        "features": [
            {"id": "payment_gateway", "label": "Integration with a payment gateway",
             "patterns": [r"stripe", r"paypal", r"razorpay", r"payment_intent"]},
            {"id": "inventory_check", "label": "Stock/inventory check before checkout",
             "patterns": [r"stock", r"inventory", r"out of stock"]},
            {"id": "cart_persistence", "label": "Cart persistence across requests/sessions",
             "patterns": [r"session\[.?cart", r"cart_id", r"cart\s*=\s*"]},
            {"id": "order_confirmation", "label": "Order confirmation (email/receipt) after checkout",
             "patterns": [r"confirmation", r"receipt", r"send.?email"]},
            {"id": "price_validation", "label": "Server-side validation of prices/quantities",
             "patterns": [r"validate", r"quantity\s*[<>]", r"price\s*[<>]"]},
        ]
    },
    {
        "id": "todo_app",
        "name": "To-Do / Task Manager",
        "existing_reference": "typical existing to-do/task-manager apps",
        "detect_keywords": ["todo", "task", "reminder", "due date", "checklist"],
        "features": [
            {"id": "persistent_storage", "label": "Persistent storage of tasks (database or file, not just memory)",
             "patterns": [r"sqlite", r"\.db\b", r"json\.dump", r"database"]},
            {"id": "completion_toggle", "label": "Marking tasks complete/incomplete",
             "patterns": [r"complete", r"is_done", r"status\s*=\s*['\"]?done"]},
            {"id": "due_dates", "label": "Due dates or reminders",
             "patterns": [r"due_date", r"deadline", r"reminder"]},
            {"id": "search_filter", "label": "Searching or filtering tasks",
             "patterns": [r"filter\(", r"search"]},
        ]
    },
    {
        "id": "file_upload",
        "name": "File Upload / Storage Service",
        "existing_reference": "typical existing file-upload/storage services",
        "detect_keywords": ["upload", "storage", "s3", "multer", "file_storage"],
        "features": [
            {"id": "type_size_validation", "label": "File type/size validation on upload",
             "patterns": [r"allowed_extensions", r"max_size", r"mimetype", r"content_length"]},
            {"id": "malware_scan", "label": "Malware/virus scanning of uploaded files",
             "patterns": [r"virus", r"malware", r"clamav"]},
            {"id": "access_control", "label": "Access control on who can download a file",
             "patterns": [r"require_auth", r"permission", r"owner_id"]},
            {"id": "unique_naming", "label": "Unique filename generation to prevent overwrites",
             "patterns": [r"uuid", r"secure_filename", r"token_hex"]},
        ]
    },
    {
        "id": "weather_app",
        "name": "Weather App",
        "existing_reference": "typical existing weather apps built on a public weather API",
        "detect_keywords": ["weather", "forecast", "temperature", "openweathermap"],
        "features": [
            {"id": "env_api_key", "label": "API key read from environment variables rather than hardcoded",
             "patterns": [r"os\.environ", r"getenv"]},
            {"id": "api_error_handling", "label": "Error handling around the weather API call",
             "patterns": [r"try\s*:", r"except"]},
            {"id": "caching", "label": "Caching responses to avoid hitting API rate limits",
             "patterns": [r"cache"]},
            {"id": "unit_conversion", "label": "Temperature unit conversion (°C/°F)",
             "patterns": [r"celsius", r"fahrenheit", r"[°]?[cf]\b"]},
        ]
    },
    {
        "id": "url_shortener",
        "name": "URL Shortener",
        "existing_reference": "typical existing URL-shortener services",
        "detect_keywords": ["shorten", "short url", "redirect", "slug"],
        "features": [
            {"id": "collision_safe_codes", "label": "Collision-safe short code generation",
             "patterns": [r"uuid", r"random\.", r"hashlib"]},
            {"id": "redirect_handling", "label": "HTTP redirect handling for short links",
             "patterns": [r"redirect\(", r"302", r"301"]},
            {"id": "link_expiry", "label": "Expiry of short links",
             "patterns": [r"expire", r"ttl"]},
            {"id": "click_analytics", "label": "Click tracking/analytics on short links",
             "patterns": [r"click_count", r"analytics", r"hits\s*\+"]},
        ]
    },
]


def _collect_source_text(project_path: str):
    root = Path(project_path).resolve()
    chunks = []
    total_bytes = 0
    files_scanned = 0
    for p in _iter_files(root):
        if files_scanned >= MAX_CATEGORY_SCAN_FILES or total_bytes >= MAX_CATEGORY_SCAN_BYTES:
            break
        lines = _read_text_lines(p)
        if lines is None:
            continue
        text = "\n".join(lines)
        chunks.append(p.name.lower() + "\n" + text)
        total_bytes += len(text)
        files_scanned += 1
    return "\n".join(chunks)


def detect_category(source_text: str):
    """Scores each known category against the uploaded project's combined source text and returns the best match."""
    lowered = source_text.lower()
    best, best_score = None, 0
    for cat in CATEGORY_REGISTRY:
        score = sum(lowered.count(kw) for kw in cat["detect_keywords"])
        if score > best_score:
            best, best_score = cat, score
    if best and best_score >= 2:
        return best, best_score
    return None, best_score


def compare_projects(project_path: str = None):
    """
    Detects what category of project was uploaded and compares it against
    a feature checklist typical of existing, real-world implementations of
    that same category. Falls back to an "unclassified" result when no
    project_path is given or no category can be confidently detected.
    """
    if not project_path:
        return {
            "detected": False,
            "note": "No project was supplied to compare — run this from a project verification to get a category-specific comparison."
        }

    source_text = _collect_source_text(project_path)
    category, score = detect_category(source_text)

    if not category:
        return {
            "detected": False,
            "score": score,
            "note": (
                "RunProof could not confidently classify this project into a known category "
                "(face recognition, authentication, chatbot, e-commerce, to-do app, file upload service, "
                "weather app, URL shortener). No category-specific comparison is available for it, but the "
                "Existing Files Check above still applies."
            )
        }

    matched, missing = [], []
    for feature in category["features"]:
        pattern = re.compile("|".join(feature["patterns"]), re.IGNORECASE)
        if pattern.search(source_text):
            matched.append(feature["label"])
        else:
            missing.append(feature["label"])

    advantages = [f"Includes {label.lower()}, matching what most existing {category['name'].lower()} implementations do." for label in matched]
    disadvantages = [f"Does not appear to include {label.lower()}, which most existing {category['name'].lower()} implementations have." for label in missing]

    if not advantages:
        advantages = ["No checklist features matching typical existing implementations were detected yet."]
    if not disadvantages:
        disadvantages = ["No obvious gaps were detected against the typical feature checklist for this category."]

    return {
        "detected": True,
        "category": category["name"],
        "existing_reference": category["existing_reference"],
        "confidence_score": score,
        "matched_features": matched,
        "missing_features": missing,
        "uploaded_advantages": advantages,
        "uploaded_disadvantages": disadvantages,
        "note": (
            f"RunProof detected this project as a '{category['name']}' project and compared it against a "
            f"feature checklist typical of {category['existing_reference']}, rather than against RunProof's "
            f"own codebase."
        )
    }
