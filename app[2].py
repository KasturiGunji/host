
import os
import re
import json
import time
import sqlite3
import hashlib
import secrets
import asyncio
from io import BytesIO
from datetime import datetime, date, timedelta

import requests
import streamlit as st

import edge_tts
from gtts import gTTS


# =========================================================
# 1. APP CONFIGURATION
# =========================================================

st.set_page_config(
    page_title="GenAI Radio",
    page_icon="🎙️",
    layout="wide",
    initial_sidebar_state="expanded"
)

APP_TITLE = "GenAI Radio"
DB_NAME = "genai_radio.db"
GNEWS_URL = "https://gnews.io/api/v4/search"

st.markdown("""
<style>
    .stApp {
        background: linear-gradient(135deg, #fff7ed, #ffedd5);
        color: #431407;
    }

    [data-testid="stSidebar"] {
        background: #7c2d12;
    }

    [data-testid="stSidebar"] * {
        color: white !important;
    }

    h1, h2, h3 {
        color: #9a3412 !important;
    }

    .hero {
        background: linear-gradient(120deg, #ea580c, #fb923c);
        color: white;
        padding: 30px;
        border-radius: 20px;
        margin-bottom: 20px;
    }

    .hero h1, .hero p {
        color: white !important;
    }

    .stat {
        background: white;
        border: 1px solid #fed7aa;
        border-radius: 15px;
        padding: 18px;
        text-align: center;
        box-shadow: 0 3px 10px #0000000a;
    }

    .news-card {
        background: white;
        border: 1px solid #fed7aa;
        border-radius: 12px;
        padding: 16px;
        margin: 10px 0;
    }

    .source {
        color: #9a3412;
        font-size: 13px;
    }

    div.stButton > button {
        background: #ea580c;
        color: white;
        border: none;
        border-radius: 10px;
        font-weight: 600;
        min-height: 42px;
    }

    div.stButton > button:hover {
        background: #c2410c;
        color: white;
        border: none;
    }

    div[data-testid="stMetric"] {
        background: white;
        border: 1px solid #fed7aa;
        border-radius: 12px;
        padding: 12px;
    }

    .small-note {
        color: #78350f;
        font-size: 13px;
    }
</style>
""", unsafe_allow_html=True)


# =========================================================
# 2. TOPICS AND REGIONS
# =========================================================

TOPICS = {
    "National Affairs":
        'India government OR parliament OR policy OR Supreme Court OR ministry',

    "International Affairs":
        'international relations OR diplomacy OR United Nations OR global affairs',

    "Economy & Banking":
        'India economy OR RBI OR banking OR inflation OR budget OR finance',

    "Science & Technology":
        'ISRO OR artificial intelligence OR technology OR cybersecurity OR science',

    "Environment":
        'climate change OR environment OR pollution OR biodiversity OR renewable energy',

    "Sports & Awards":
        'India sports OR cricket OR football OR Olympics OR championship OR awards',

    "History & Culture":
        'India heritage OR archaeology OR UNESCO OR Indian culture OR history',

    "Entertainment":
        'Indian cinema OR Bollywood OR films OR entertainment'
}

INDIAN_STATES = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar",
    "Chhattisgarh", "Goa", "Gujarat", "Haryana",
    "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala",
    "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya",
    "Mizoram", "Nagaland", "Odisha", "Punjab",
    "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana",
    "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal"
]

INDIAN_UTS = [
    "Andaman and Nicobar Islands",
    "Chandigarh",
    "Dadra and Nagar Haveli and Daman and Diu",
    "Delhi",
    "Jammu and Kashmir",
    "Ladakh",
    "Lakshadweep",
    "Puducherry"
]

REGIONS = ["India", "Worldwide"] + INDIAN_STATES + INDIAN_UTS

EXAM_TYPES = [
    "UPSC",
    "SSC",
    "Banking",
    "Railways",
    "State PSC",
    "General Knowledge"
]


# =========================================================
# 3. DATABASE CONNECTION AND MIGRATION
# =========================================================

def get_db():
    connection = sqlite3.connect(DB_NAME, timeout=30)
    connection.row_factory = sqlite3.Row
    return connection


def table_columns(connection, table_name):
    rows = connection.execute(
        f"PRAGMA table_info({table_name})"
    ).fetchall()

    return {
        row["name"]: row
        for row in rows
    }


def initialize_database():
    con = get_db()
    cur = con.cursor()

    # Users table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT,
            salt TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Quiz attempts table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS quiz_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            score INTEGER NOT NULL DEFAULT 0,
            total INTEGER NOT NULL DEFAULT 0,
            topics TEXT NOT NULL DEFAULT '[]',
            day TEXT NOT NULL DEFAULT '',
            attempted_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            exam_type TEXT,
            language TEXT,
            answers TEXT
        )
    """)

    # Streak table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS streaks (
            username TEXT PRIMARY KEY,
            current_streak INTEGER DEFAULT 0,
            best_streak INTEGER DEFAULT 0,
            last_quiz_day TEXT
        )
    """)

    # Add missing columns without deleting old data.
    required_columns = {
        "users": {
            "password_hash": "TEXT",
            "salt": "TEXT",
            "created_at": "TEXT"
        },
        "quiz_attempts": {
            "username": "TEXT",
            "score": "INTEGER DEFAULT 0",
            "total": "INTEGER DEFAULT 0",
            "topics": "TEXT DEFAULT '[]'",
            "day": "TEXT DEFAULT ''",
            "attempted_at": "TEXT",
            "created_at": "TEXT",
            "exam_type": "TEXT",
            "language": "TEXT",
            "answers": "TEXT"
        },
        "streaks": {
            "current_streak": "INTEGER DEFAULT 0",
            "best_streak": "INTEGER DEFAULT 0",
            "last_quiz_day": "TEXT"
        }
    }

    for table, columns in required_columns.items():
        existing = table_columns(con, table)

        for column, definition in columns.items():
            if column not in existing:
                cur.execute(
                    f"ALTER TABLE {table} "
                    f"ADD COLUMN {column} {definition}"
                )

    # Repair older records where possible.
    cur.execute("""
        UPDATE users
        SET created_at = CURRENT_TIMESTAMP
        WHERE created_at IS NULL OR created_at = ''
    """)

    cur.execute("""
        UPDATE quiz_attempts
        SET topics = '[]'
        WHERE topics IS NULL OR topics = ''
    """)

    cur.execute("""
        UPDATE quiz_attempts
        SET created_at = CURRENT_TIMESTAMP
        WHERE created_at IS NULL OR created_at = ''
    """)

    cur.execute("""
        UPDATE quiz_attempts
        SET day = COALESCE(
            NULLIF(attempted_at, ''),
            DATE('now', 'localtime')
        )
        WHERE day IS NULL OR day = ''
    """)

    cur.execute("""
        UPDATE quiz_attempts
        SET attempted_at = day
        WHERE attempted_at IS NULL OR attempted_at = ''
    """)

    con.commit()
    con.close()


initialize_database()


# =========================================================
# 4. PASSWORD SECURITY
# =========================================================

def hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        200000
    ).hex()


def create_account(username, password):
    username = username.strip()

    if len(username) < 3:
        return False, "Username must have at least 3 characters."

    if len(password) < 6:
        return False, "Password must have at least 6 characters."

    salt = secrets.token_hex(16)
    password_hash = hash_password(password, salt)

    con = get_db()

    try:
        con.execute("""
            INSERT INTO users (username, password_hash, salt)
            VALUES (?, ?, ?)
        """, (username, password_hash, salt))

        con.commit()
        return True, "Account created successfully."

    except sqlite3.IntegrityError:
        return False, "This username already exists."

    except Exception as error:
        return False, f"Could not create account: {error}"

    finally:
        con.close()


def verify_login(username, password):
    con = get_db()

    row = con.execute("""
        SELECT * FROM users
        WHERE username = ?
    """, (username.strip(),)).fetchone()

    con.close()

    if not row:
        return False

    stored_hash = row["password_hash"]
    salt = row["salt"]

    # New secure password format
    if stored_hash and salt:
        return secrets.compare_digest(
            hash_password(password, salt),
            stored_hash
        )

    # Legacy SHA-256 compatibility
    if stored_hash:
        old_hash = hashlib.sha256(
            password.encode("utf-8")
        ).hexdigest()

        if secrets.compare_digest(old_hash, stored_hash):
            new_salt = secrets.token_hex(16)
            new_hash = hash_password(password, new_salt)

            con = get_db()
            con.execute("""
                UPDATE users
                SET password_hash = ?, salt = ?
                WHERE username = ?
            """, (new_hash, new_salt, username.strip()))
            con.commit()
            con.close()

            return True

    return False


# =========================================================
# 5. LOGIN AND ACCOUNT SCREEN
# =========================================================

def login_screen():
    st.markdown("""
    <div class="hero">
        <h1>🎙️ GenAI Radio</h1>
        <p>Your daily dose of knowledge</p>
        <p>Listen · Learn · Level up</p>
    </div>
    """, unsafe_allow_html=True)

    st.subheader("Welcome to your learning studio")

    login_tab, signup_tab = st.tabs(
        ["Login", "Create account"]
    )

    with login_tab:
        with st.form("login_form"):
            username = st.text_input("Username")
            password = st.text_input(
                "Password",
                type="password"
            )
            submitted = st.form_submit_button(
                "Login",
                use_container_width=True
            )

        if submitted:
            if verify_login(username, password):
                st.session_state.username = username.strip()
                st.rerun()
            else:
                st.error("Invalid username or password.")

    with signup_tab:
        with st.form("signup_form"):
            new_username = st.text_input(
                "Choose username",
                key="new_username"
            )

            new_password = st.text_input(
                "Choose password",
                type="password",
                key="new_password"
            )

            confirm_password = st.text_input(
                "Confirm password",
                type="password"
            )

            create = st.form_submit_button(
                "Create account",
                use_container_width=True
            )

        if create:
            if new_password != confirm_password:
                st.error("Passwords do not match.")
            else:
                success, message = create_account(
                    new_username,
                    new_password
                )

                if success:
                    st.success(message)
                    st.info("Now go to Login.")
                else:
                    st.error(message)


# =========================================================
# 6. NEWS FETCHING
# =========================================================

def clean_text(value):
    if not value:
        return ""

    value = re.sub(r"<[^>]+>", " ", str(value))
    value = re.sub(r"\s+", " ", value)

    return value.strip()


def article_identity(article):
    title = clean_text(article.get("title", "")).lower()
    title = re.sub(r"[^a-z0-9 ]", "", title)

    return title


def fetch_news(api_key, topic, region, hours_back=72):
    if not api_key:
        return [], "Enter your GNews API key."

    topic_query = TOPICS[topic]

    if region == "India":
        region_query = "India"
    elif region == "Worldwide":
        region_query = "world OR international"
    else:
        region_query = f'"{region}"'

    query = f"({topic_query}) AND ({region_query})"

    params = {
        "q": query,
        "lang": "en",
        "max": 10,
        "sortby": "publishedAt",
        "apikey": api_key
    }

    try:
        response = requests.get(
            GNEWS_URL,
            params=params,
            timeout=25
        )

        if response.status_code == 429:
            return [], (
                "GNews rate limit reached. "
                "Wait before trying again."
            )

        if response.status_code == 403:
            return [], (
                "Your GNews plan may not allow this request."
            )

        response.raise_for_status()

        data = response.json()
        articles = data.get("articles", [])

        cutoff = datetime.now().astimezone() - timedelta(
            hours=hours_back
        )

        cleaned_articles = []
        seen = set()

        for article in articles:
            title = clean_text(article.get("title"))
            description = clean_text(
                article.get("description")
            )

            if not title or len(title) < 12:
                continue

            identity = article_identity(article)

            if identity in seen:
                continue

            seen.add(identity)

            published = article.get("publishedAt")

            if published:
                try:
                    published_date = datetime.fromisoformat(
                        published.replace("Z", "+00:00")
                    )

                    if published_date < cutoff:
                        continue

                except ValueError:
                    pass

            article["title"] = title
            article["description"] = description
            article["content"] = clean_text(
                article.get("content")
            )

            cleaned_articles.append(article)

        cleaned_articles.sort(
            key=lambda item: item.get("publishedAt", ""),
            reverse=True
        )

        return cleaned_articles, None

    except requests.exceptions.Timeout:
        return [], "News request timed out. Please try again."

    except requests.exceptions.RequestException as error:
        return [], f"News provider error: {error}"

    except Exception as error:
        return [], f"Could not load news: {error}"


# =========================================================
# 7. SCRIPT GENERATION
# =========================================================

def estimate_word_limit(minutes):
    return minutes * 125


def article_summary(article):
    description = article.get("description", "")
    content = article.get("content", "")

    summary = description or content

    summary = clean_text(summary)

    if not summary:
        summary = (
            "Further details are available in the "
            "original news report."
        )

    return summary


def create_script(articles, minutes, topics):
    target_words = estimate_word_limit(minutes)

    lines = [
        "Welcome to GenAI Radio.",
        "Your daily dose of knowledge.",
        "Let us explore the important developments."
    ]

    used_words = len(" ".join(lines).split())

    for index, article in enumerate(articles, start=1):
        title = article.get("title", "")
        summary = article_summary(article)

        section = (
            f"News update {index}. "
            f"{title}. "
            f"{summary}. "
            "For more information, please refer to the "
            "original source linked in the news desk."
        )

        section_words = len(section.split())

        if used_words + section_words > target_words:
            remaining = target_words - used_words

            if remaining < 20:
                break

            section = " ".join(section.split()[:remaining])

        lines.append(section)
        used_words += len(section.split())

        if used_words >= target_words:
            break

    lines.append(
        "That is today's briefing from GenAI Radio. "
        "Thank you for listening. Stay informed and keep learning."
    )

    return "\n\n".join(lines)


# =========================================================
# 8. TEXT TO SPEECH
# =========================================================

# Audio is cached by transcript and language. This prevents Streamlit reruns
# from repeatedly calling an external text-to-speech service.
VOICE_OPTIONS = {
    "English": {"edge": "en-US-AriaNeural", "gtts": "en"},
    "Hindi": {"edge": "hi-IN-SwaraNeural", "gtts": "hi"},
    "Telugu": {"edge": "te-IN-ShrutiNeural", "gtts": "te"}
}


async def _edge_tts_bytes(script, voice):
    audio_buffer = BytesIO()
    communicate = edge_tts.Communicate(
        text=script,
        voice=voice,
        rate="+0%"
    )
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio_buffer.write(chunk["data"])
    return audio_buffer.getvalue()


@st.cache_data(ttl=86400, max_entries=32, show_spinner=False)
def _cached_audio_bytes(script, language):
    """Generate MP3 once and reuse it for identical transcript/language."""
    settings = VOICE_OPTIONS.get(language, VOICE_OPTIONS["English"])
    edge_error = None

    # Microsoft Edge's neural TTS is the primary provider. It avoids the
    # Google gTTS endpoint that returned HTTP 429 in the previous version.
    try:
        audio_bytes = asyncio.run(
            _edge_tts_bytes(script, settings["edge"])
        )
        if audio_bytes and len(audio_bytes) > 100:
            return audio_bytes, None
        edge_error = "The primary speech service returned empty audio."
    except Exception as error:
        edge_error = str(error)

    # gTTS is a secondary fallback. It is attempted only if Edge TTS fails;
    # no rapid retry loop is used, to avoid worsening provider rate limits.
    try:
        buffer = BytesIO()
        gTTS(text=script, lang=settings["gtts"], timeout=(10, 30)).write_to_fp(buffer)
        audio_bytes = buffer.getvalue()
        if audio_bytes and len(audio_bytes) > 100:
            return audio_bytes, None
        return None, "The backup speech service returned empty audio."
    except Exception as fallback_error:
        fallback_text = str(fallback_error)
        if "429" in fallback_text or "Too Many Requests" in fallback_text:
            return None, (
                "Both speech services are currently limiting requests. "
                "Please wait a while before trying again. Your podcast "
                "transcript is still available."
            )
        return None, (
            "Audio could not be generated. The primary service reported: "
            f"{edge_error}. Backup service reported: {fallback_text}"
        )


def generate_audio(script, language="English"):
    if not script or not script.strip():
        return None, "The podcast transcript is empty."

    try:
        audio_bytes, error = _cached_audio_bytes(
            script.strip(), language
        )
        if error:
            return None, error
        if not audio_bytes:
            return None, "Audio generation did not return an MP3 file."
        return audio_bytes, None
    except Exception as error:
        return None, f"Audio generation error: {error}"


# =========================================================
# 9. QUIZ GENERATION
# =========================================================

def create_quiz(articles, exam_type):
    """Create varied, news-grounded MCQs using the selected article headlines.

    Each question has a different focus/stem. Distractors are other real
    headlines from the same briefing, rather than repeated placeholder text.
    """
    usable_articles = []
    seen_titles = set()
    for article in articles:
        title = clean_text(article.get("title", ""))
        summary = article_summary(article)
        if title and title.lower() not in seen_titles:
            seen_titles.add(title.lower())
            usable_articles.append((article, title, summary))

    if not usable_articles:
        return []

    # Keep the quiz focused and make every distractor a real item from this
    # briefing. The category is inferred only from clear headline keywords.
    category_rules = [
        ("economy and trade", ("import", "export", "trade", "economy", "economic", "bank", "rupee", "inflation", "tax", "duty", "investment", "digital asset", "transaction")),
        ("government and public policy", ("government", "parliament", "minister", "ministry", "bill", "act", "policy", "scheme", "court", "supreme court", "election")),
        ("international relations", ("india", "maldives", "china", "us ", "united states", "pakistan", "bangladesh", "foreign", "diplomatic", "border", "country")),
        ("science and technology", ("science", "technology", "tech", "isro", "space", "ai", "artificial intelligence", "digital", "cyber", "satellite")),
        ("transport and infrastructure", ("railway", "railways", "train", "bullet train", "metro", "airport", "highway", "infrastructure", "road")),
        ("environment and climate", ("climate", "environment", "pollution", "forest", "wildlife", "renewable", "energy", "weather")),
        ("sports", ("cricket", "football", "sports", "olympic", "tournament", "championship", "player")),
        ("health", ("health", "hospital", "medical", "disease", "vaccine", "doctor")),
    ]

    question_templates = [
        "Which headline reports the key development in {category}?",
        "For the {category} section, which news report should a reader study?",
        "Which of these reports is mainly about {category}?",
        "Which headline best matches the briefing's {category} update?",
        "Identify the report covering this {category} development:",
    ]

    def classify(title, summary):
        text = (title + " " + summary).lower()
        for category, keywords in category_rules:
            if any(word in text for word in keywords):
                return category
        return "current affairs"

    quiz = []
    count = min(5, len(usable_articles))
    for index in range(count):
        article, title, summary = usable_articles[index]
        category = classify(title, summary)

        # Use different real headlines as distractors. Rotate the source list
        # so the options are not always in the same order.
        other_titles = [item[1] for j, item in enumerate(usable_articles) if j != index]
        distractors = []
        for offset in range(len(other_titles)):
            candidate = other_titles[(index + offset) % len(other_titles)]
            if candidate != title and candidate not in distractors:
                distractors.append(candidate)
            if len(distractors) == 3:
                break

        # If fewer than four articles were returned, use distinct, grounded
        # descriptions of the current report as fallback options.
        fallback_options = [
            f"A report unrelated to {category}",
            f"A general background article, not a new {category} development",
            f"An opinion piece rather than a reported {category} update",
        ]
        for fallback in fallback_options:
            if len(distractors) >= 3:
                break
            if fallback not in distractors and fallback != title:
                distractors.append(fallback)

        options = [title] + distractors[:3]
        # Rotate the correct answer position across questions.
        correct_position = index % len(options)
        options[0], options[correct_position] = options[correct_position], options[0]

        question = question_templates[index % len(question_templates)].format(
            category=category
        )

        quiz.append({
            "question": question,
            "options": options,
            "answer": title,
            "explanation": summary,
            "source": article.get("url", ""),
            "publisher": article.get("source", {}).get("name", "News source"),
            "published": article.get("publishedAt", ""),
        })

    return quiz


# =========================================================
# 10. DATABASE SAVE: LEGACY-SCHEMA SAFE
# =========================================================

def save_quiz(
    username,
    score,
    total,
    topics,
    exam_type,
    language,
    answers
):
    con = get_db()
    cur = con.cursor()

    today = date.today().isoformat()
    now = datetime.now().isoformat(timespec="seconds")

    try:
        # Check the actual existing table structure.
        columns = table_columns(con, "quiz_attempts")

        values = {
            "username": username,
            "score": int(score),
            "total": int(total),
            "topics": json.dumps(topics),
            "day": today,
            "attempted_at": now,
            "created_at": now,
            "created_on": now,
            "exam_type": exam_type,
            "language": language,
            "answers": json.dumps(answers),
            "date": today,
            "quiz_date": today,
            "timestamp": now
        }

        insert_columns = []
        insert_values = []

        for name, info in columns.items():
            # Never insert an automatically generated integer ID.
            if info["pk"] and "INT" in str(info["type"]).upper():
                continue

            if name in values:
                insert_columns.append(name)
                insert_values.append(values[name])
                continue

            # Leave columns with defaults out of the INSERT.
            has_default = info["dflt_value"] is not None

            if has_default or not info["notnull"]:
                continue

            # Supply a fallback for other mandatory legacy columns.
            column_type = str(info["type"]).upper()

            if "INT" in column_type:
                fallback = 0
            elif any(
                word in column_type
                for word in ["REAL", "FLOAT", "DOUBLE"]
            ):
                fallback = 0.0
            elif "BLOB" in column_type:
                fallback = sqlite3.Binary(b"")
            else:
                fallback = ""

            insert_columns.append(name)
            insert_values.append(fallback)

        if not insert_columns:
            raise Exception("No usable quiz columns were found.")

        placeholders = ", ".join(["?"] * len(insert_columns))
        column_names = ", ".join(
            f'"{name}"' for name in insert_columns
        )

        sql = (
            f"INSERT INTO quiz_attempts "
            f"({column_names}) VALUES ({placeholders})"
        )

        cur.execute(sql, insert_values)

        # Create streak record if it does not exist.
        cur.execute("""
            INSERT OR IGNORE INTO streaks
            (username, current_streak, best_streak, last_quiz_day)
            VALUES (?, 0, 0, NULL)
        """, (username,))

        streak_row = cur.execute("""
            SELECT current_streak, best_streak, last_quiz_day
            FROM streaks
            WHERE username = ?
        """, (username,)).fetchone()

        current = int(streak_row["current_streak"] or 0)
        best = int(streak_row["best_streak"] or 0)
        last_day = streak_row["last_quiz_day"]

        # A user gets at most one streak increase per calendar day.
        if last_day != today:
            if last_day:
                try:
                    previous = date.fromisoformat(last_day)
                    yesterday = date.today() - timedelta(days=1)

                    if previous == yesterday:
                        current += 1
                    else:
                        current = 1

                except ValueError:
                    current = 1
            else:
                current = 1

            best = max(best, current)

            cur.execute("""
                UPDATE streaks
                SET current_streak = ?,
                    best_streak = ?,
                    last_quiz_day = ?
                WHERE username = ?
            """, (current, best, today, username))

        con.commit()
        return True, "Quiz result saved successfully."

    except Exception as error:
        con.rollback()
        return False, f"Could not save quiz results: {error}"

    finally:
        con.close()


# =========================================================
# 11. USER STATISTICS
# =========================================================

def get_stats(username):
    con = get_db()

    row = con.execute("""
        SELECT current_streak, best_streak, last_quiz_day
        FROM streaks
        WHERE username = ?
    """, (username,)).fetchone()

    current = 0
    best = 0

    if row:
        current = int(row["current_streak"] or 0)
        best = int(row["best_streak"] or 0)

        last_day = row["last_quiz_day"]

        if last_day:
            try:
                last_date = date.fromisoformat(last_day)

                if last_date < date.today() - timedelta(days=1):
                    current = 0

            except ValueError:
                current = 0

    attempts_row = con.execute("""
        SELECT COUNT(*) AS total
        FROM quiz_attempts
        WHERE username = ?
    """, (username,)).fetchone()

    attempts = int(attempts_row["total"] or 0)

    con.close()

    return current, best, attempts


def get_history(username):
    con = get_db()

    columns = table_columns(con, "quiz_attempts")

    date_column = (
        "created_at"
        if "created_at" in columns
        else "attempted_at"
    )

    rows = con.execute(f"""
        SELECT score, total, topics, exam_type,
               "{date_column}" AS quiz_time
        FROM quiz_attempts
        WHERE username = ?
        ORDER BY id DESC
        LIMIT 30
    """, (username,)).fetchall()

    con.close()

    return rows


# =========================================================
# 12. SIDEBAR
# =========================================================

def show_sidebar(username):
    with st.sidebar:
        st.markdown("# 🧡 GenAI Radio")
        st.caption("Listen · Learn · Level up")

        st.divider()

        st.write(f"Signed in as **{username}**")

        page = st.radio(
            "Navigate",
            [
                "Dashboard",
                "Create your radio",
                "News desk",
                "Podcast",
                "Quiz",
                "Results"
            ]
        )

        st.divider()

        if st.button("Logout", use_container_width=True):
            for key in list(st.session_state.keys()):
                del st.session_state[key]

            st.rerun()

    return page


# =========================================================
# 13. DASHBOARD
# =========================================================

def dashboard(username):
    current, best, attempts = get_stats(username)

    st.markdown("""
    <div class="hero">
        <h1>🎙️ GenAI Radio</h1>
        <p>Your daily dose of knowledge</p>
        <p>Listen · Learn · Level up</p>
        <p>A current-affairs learning studio for competitive-exam aspirants.</p>
    </div>
    """, unsafe_allow_html=True)

    st.subheader("Your learning progress")

    col1, col2, col3 = st.columns(3)

    with col1:
        st.metric("🔥 Current streak", f"{current} days")

    with col2:
        st.metric("🏆 Best streak", f"{best} days")

    with col3:
        st.metric("🧠 Quizzes attempted", attempts)

    st.divider()

    st.subheader("✨ Create your radio")

    st.write(
        "Choose your topics, select your preferred duration, "
        "listen to your briefing and complete the quiz."
    )

    if st.button(
        "Create today's radio 🎧",
        use_container_width=True
    ):
        st.session_state.page_override = "Create your radio"
        st.rerun()


# =========================================================
# 14. CREATE YOUR RADIO
# =========================================================

def create_radio_page():
    st.title("✨ Create your radio")

    st.write(
        "Build a current-affairs briefing based on your interests."
    )

    api_key = st.text_input(
        "GNews API key",
        type="password",
        help="Your API key is used only for this session."
    )

    col1, col2 = st.columns(2)

    with col1:
        exam_type = st.selectbox(
            "Prepare for",
            EXAM_TYPES
        )

        region = st.selectbox(
            "News region",
            REGIONS
        )

    with col2:
        duration = st.select_slider(
            "Podcast duration",
            options=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
            value=3,
            format_func=lambda x: f"{x} minute(s)"
        )

        hours_back = st.selectbox(
            "News time window",
            [24, 48, 72, 168],
            index=2,
            format_func=lambda x: (
                f"Last {x} hours"
                if x < 168 else "Last 7 days"
            )
        )

    selected_topics = st.multiselect(
        "Choose your topics (maximum 3)",
        list(TOPICS.keys()),
        default=["National Affairs", "Economy & Banking"]
    )

    st.caption(
        "Choose one, two or three topics for your briefing."
    )

    if st.button(
        "🎙️ Generate my radio",
        use_container_width=True
    ):
        if not api_key:
            st.error("Please enter your GNews API key.")

        elif not selected_topics:
            st.error("Choose at least one topic.")

        elif len(selected_topics) > 3:
            st.error("You can choose a maximum of three topics.")

        else:
            all_articles = []
            errors = []

            progress = st.progress(0)
            status = st.empty()

            for index, topic in enumerate(selected_topics):
                status.write(f"Fetching {topic}...")

                articles, error = fetch_news(
                    api_key,
                    topic,
                    region,
                    hours_back
                )

                if error:
                    errors.append(f"{topic}: {error}")

                for article in articles:
                    article["selected_topic"] = topic
                    all_articles.append(article)

                progress.progress(
                    int((index + 1) / len(selected_topics) * 100)
                )

                # Avoid hitting the provider too quickly.
                if index < len(selected_topics) - 1:
                    time.sleep(1.2)

            # Remove duplicates across topics.
            unique = {}
            for article in all_articles:
                identity = article_identity(article)

                if identity and identity not in unique:
                    unique[identity] = article

            all_articles = list(unique.values())

            if not all_articles:
                st.error(
                    "No matching articles were found. "
                    "Check your API key, quota, region or time window."
                )

                for error in errors:
                    st.warning(error)

            else:
                script = create_script(
                    all_articles,
                    duration,
                    selected_topics
                )

                quiz = create_quiz(
                    all_articles,
                    exam_type
                )

                st.session_state.radio_articles = all_articles
                st.session_state.radio_script = script
                st.session_state.radio_quiz = quiz
                st.session_state.radio_topics = selected_topics
                st.session_state.radio_exam = exam_type
                st.session_state.radio_duration = duration
                st.session_state.radio_language = "English"
                st.session_state.radio_api_key = api_key
                st.session_state.pop("audio_bytes", None)
                st.session_state.pop("audio_script_hash", None)
                st.session_state.pop("audio_language", None)

                st.success(
                    f"Your briefing is ready with "
                    f"{len(all_articles)} news articles."
                )

                st.info(
                    "Open the News desk, Podcast and Quiz sections "
                    "from the sidebar."
                )

                if errors:
                    with st.expander("Some topic requests had issues"):
                        for error in errors:
                            st.write(error)


# =========================================================
# 15. NEWS DESK
# =========================================================

def news_desk_page():
    st.title("📰 News desk")

    articles = st.session_state.get(
        "radio_articles", []
    )

    if not articles:
        st.info("Generate your radio first to see today's news.")
        return

    st.write(f"Found **{len(articles)}** selected news articles.")

    for index, article in enumerate(articles, start=1):
        title = article.get("title", "News update")
        summary = article_summary(article)

        source = article.get("source", {}).get(
            "name", "News provider"
        )

        published = article.get("publishedAt", "")
        url = article.get("url", "#")
        topic = article.get("selected_topic", "Current Affairs")

        with st.container(border=True):
            st.markdown(f"### {index}. {title}")

            st.caption(
                f"{topic} · {source} · {published}"
            )

            st.write(summary)

            if url and url != "#":
                st.markdown(
                    f"[Read original source ↗]({url})"
                )


# =========================================================
# 16. PODCAST PAGE
# =========================================================

def podcast_page():
    st.title("🎧 Your podcast")

    script = st.session_state.get("radio_script")

    if not script:
        st.info("Generate your radio first.")
        return

    st.caption(
        f"Selected duration: "
        f"{st.session_state.get('radio_duration', 3)} minutes"
    )

    st.subheader("Podcast transcript")

    st.text_area(
        "Transcript",
        value=script,
        height=400
    )

    language = st.session_state.get("radio_language", "English")

    if st.button(
        "Generate audio",
        use_container_width=True
    ):
        with st.spinner("Preparing your podcast audio..."):
            audio_bytes, error = generate_audio(script, language)

        if audio_bytes:
            st.session_state.audio_bytes = audio_bytes
            st.session_state.audio_script_hash = hashlib.sha256(
                script.encode("utf-8")
            ).hexdigest()
            st.session_state.audio_language = language
            st.success("Podcast audio generated successfully.")

        else:
            st.warning(error)

    audio_bytes = st.session_state.get("audio_bytes")
    current_hash = hashlib.sha256(script.encode("utf-8")).hexdigest()

    # Do not play an old recording if the user has generated a new radio.
    if (
        audio_bytes
        and st.session_state.get("audio_script_hash") == current_hash
        and st.session_state.get("audio_language") == language
    ):
        st.audio(audio_bytes, format="audio/mp3")
        st.download_button(
            "Download podcast MP3",
            data=audio_bytes,
            file_name="genai_radio_podcast.mp3",
            mime="audio/mpeg",
            use_container_width=True
        )

    st.divider()

    st.subheader("Sources used")

    articles = st.session_state.get(
        "radio_articles", []
    )

    for article in articles:
        source = article.get("source", {}).get(
            "name", "News source"
        )

        url = article.get("url", "")
        title = article.get("title", "")

        st.markdown(
            f"**{title}**  \n"
            f"Publisher: {source}  \n"
            f"[Open original report ↗]({url})"
        )


# =========================================================
# 17. QUIZ PAGE
# =========================================================

def quiz_page(username):
    st.title("🧠 Test your knowledge")

    quiz = st.session_state.get("radio_quiz", [])

    if not quiz:
        st.info("Generate your radio first to receive a quiz.")
        return

    if st.session_state.get("quiz_submitted"):
        st.success("You have already submitted this quiz.")

        st.write(
            f"Score: {st.session_state.get('quiz_score', 0)}"
            f"/{len(quiz)}"
        )

        if st.button("Start a new radio"):
            st.session_state.quiz_submitted = False
            st.session_state.pop("radio_quiz", None)
            st.rerun()

        return

    st.write(
        f"Exam category: "
        f"**{st.session_state.get('radio_exam', 'General Knowledge')}**"
    )

    st.write(
        "Read each question carefully and select one answer."
    )

    selected_answers = {}

    for index, question in enumerate(quiz):
        st.markdown(f"### Question {index + 1}")

        st.write(question["question"])

        selected_answers[str(index)] = st.radio(
            question["question"],
            question["options"],
            key=f"quiz_answer_{index}",
            index=None,
            label_visibility="collapsed"
        )

    if st.button(
        "Submit quiz",
        use_container_width=True
    ):
        unanswered = [
            index
            for index, answer in selected_answers.items()
            if answer is None
        ]

        if unanswered:
            st.warning(
                "Please answer all questions before submitting."
            )
            return

        score = 0
        review = []

        for index, question in enumerate(quiz):
            chosen = selected_answers[str(index)]
            correct = question["answer"]

            is_correct = chosen == correct

            if is_correct:
                score += 1

            review.append({
                "question": question["question"],
                "selected": chosen,
                "correct": correct,
                "is_correct": is_correct,
                "explanation": question["explanation"],
                "source": question["source"],
                "publisher": question["publisher"],
                "published": question["published"]
            })

        success, message = save_quiz(
            username=username,
            score=score,
            total=len(quiz),
            topics=st.session_state.get(
                "radio_topics", []
            ),
            exam_type=st.session_state.get(
                "radio_exam", "General Knowledge"
            ),
            language=st.session_state.get(
                "radio_language", "English"
            ),
            answers=review
        )

        if success:
            st.session_state.quiz_submitted = True
            st.session_state.quiz_score = score
            st.session_state.quiz_review = review

            st.success(message)
            st.rerun()

        else:
            st.error(message)


# =========================================================
# 18. RESULTS AND ANSWER REVIEW
# =========================================================

def results_page(username):
    st.title("🏆 Your results")

    if st.session_state.get("quiz_submitted"):
        score = st.session_state.get("quiz_score", 0)
        review = st.session_state.get("quiz_review", [])

        total = len(review)

        st.subheader("Latest quiz result")

        col1, col2 = st.columns(2)

        with col1:
            st.metric("Your score", f"{score}/{total}")

        with col2:
            percentage = (
                round(score / total * 100)
                if total else 0
            )
            st.metric("Percentage", f"{percentage}%")

        if percentage >= 80:
            st.success("Excellent work! Keep it up.")
        elif percentage >= 50:
            st.info("Good effort. Revise the explanations.")
        else:
            st.warning("Keep practising. You will improve.")

        st.divider()
        st.subheader("Answer review")

        for index, item in enumerate(review, start=1):
            with st.container(border=True):
                st.markdown(
                    f"**Question {index}:** {item['question']}"
                )

                if item["is_correct"]:
                    st.success("Correct answer")
                else:
                    st.error("Incorrect answer")

                st.write(
                    f"Your answer: {item['selected']}"
                )

                st.write(
                    f"Correct answer: {item['correct']}"
                )

                st.write(
                    f"Explanation: {item['explanation']}"
                )

                if item["source"]:
                    st.markdown(
                        f"[Read source ↗]({item['source']})"
                    )

    st.divider()

    st.subheader("📚 Quiz history")

    history = get_history(username)

    if not history:
        st.info("You have not completed any quizzes yet.")
        return

    for row in history:
        with st.container(border=True):
            st.write(
                f"**Score:** {row['score']}/{row['total']}"
            )

            st.caption(
                f"Exam: {row['exam_type'] or 'Not specified'}"
            )

            st.caption(
                f"Date: {row['quiz_time'] or row['day']}"
            )

            try:
                topics = json.loads(row["topics"] or "[]")
                st.write(
                    "Topics: " + ", ".join(topics)
                )
            except Exception:
                st.write("Topics: Not available")


# =========================================================
# 19. MAIN APP
# =========================================================

def main():
    if "username" not in st.session_state:
        login_screen()
        return

    username = st.session_state.username

    page = show_sidebar(username)

    # Allow dashboard button to navigate.
    if "page_override" in st.session_state:
        page = st.session_state.pop("page_override")

    if page == "Dashboard":
        dashboard(username)

    elif page == "Create your radio":
        create_radio_page()

    elif page == "News desk":
        news_desk_page()

    elif page == "Podcast":
        podcast_page()

    elif page == "Quiz":
        quiz_page(username)

    elif page == "Results":
        results_page(username)


if __name__ == "__main__":
    main()
