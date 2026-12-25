"""Curated skill / role / location taxonomy.

This powers the deterministic (no-LLM) half of the system: JD skill extraction,
skill matching, ATS keyword scoring and query parsing. It is intentionally
hand-maintained and biased toward the AI/ML/GenAI/SDE hiring market in India.

Adding an entry here immediately improves extraction and matching everywhere.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.models.enums import SkillCategory
from app.services.text import normalize_text


@dataclass(frozen=True)
class SkillEntry:
    canonical: str
    category: SkillCategory
    aliases: tuple[str, ...] = ()
    #: Related skills that partially satisfy this requirement (0.5 credit).
    related: tuple[str, ...] = ()
    #: Weight in ATS/keyword scoring; high-signal skills matter more.
    weight: float = 1.0
    #: True when the canonical name is also an ordinary English word ("Go",
    #: "C", "R", "Express"). For these, the bare name is NOT matched — only the
    #: unambiguous aliases are. A missed skill is a far smaller problem than
    #: telling a candidate an aviation job requires "Express".
    ambiguous: bool = False


_SKILLS: tuple[SkillEntry, ...] = (
    # ---------------- programming languages ----------------
    SkillEntry("Python", SkillCategory.PROGRAMMING_LANGUAGE, ("python3", "py"), weight=1.4),
    SkillEntry("Java", SkillCategory.PROGRAMMING_LANGUAGE, ("core java", "java8", "java 8")),
    SkillEntry("JavaScript", SkillCategory.PROGRAMMING_LANGUAGE, ("js", "es6", "ecmascript")),
    SkillEntry("TypeScript", SkillCategory.PROGRAMMING_LANGUAGE, ("ts",), related=("JavaScript",)),
    SkillEntry("C++", SkillCategory.PROGRAMMING_LANGUAGE, ("cpp", "c plus plus")),
    SkillEntry(
        "C",
        SkillCategory.PROGRAMMING_LANGUAGE,
        ("c language", "c programming", "embedded c", "c/c++", "c and c++"),
        ambiguous=True,
    ),
    SkillEntry("C#", SkillCategory.PROGRAMMING_LANGUAGE, ("csharp", "c sharp", "dotnet")),
    SkillEntry(
        "Go",
        SkillCategory.PROGRAMMING_LANGUAGE,
        ("golang", "go programming", "go language"),
        ambiguous=True,
    ),
    SkillEntry("Rust", SkillCategory.PROGRAMMING_LANGUAGE),
    SkillEntry(
        "SQL", SkillCategory.PROGRAMMING_LANGUAGE, ("ansi sql", "t-sql", "plsql"), weight=1.2
    ),
    SkillEntry("Bash", SkillCategory.PROGRAMMING_LANGUAGE, ("shell", "shell scripting", "zsh")),
    SkillEntry(
        "R",
        SkillCategory.PROGRAMMING_LANGUAGE,
        ("r programming", "r language", "rstats"),
        ambiguous=True,
    ),
    SkillEntry("Scala", SkillCategory.PROGRAMMING_LANGUAGE),
    SkillEntry("Kotlin", SkillCategory.PROGRAMMING_LANGUAGE),
    # ---------------- AI / ML ----------------
    SkillEntry(
        "Machine Learning",
        SkillCategory.AI_ML,
        ("ml", "machine-learning", "statistical learning"),
        weight=1.4,
    ),
    SkillEntry("Deep Learning", SkillCategory.AI_ML, ("dl", "neural networks"), weight=1.3),
    SkillEntry(
        "Natural Language Processing", SkillCategory.AI_ML, ("nlp", "text mining"), weight=1.3
    ),
    SkillEntry("Computer Vision", SkillCategory.AI_ML, ("cv", "image processing", "opencv")),
    SkillEntry(
        "Large Language Models",
        SkillCategory.AI_ML,
        ("llm", "llms", "foundation models", "gpt", "claude", "gemini"),
        weight=1.5,
    ),
    SkillEntry(
        "Generative AI",
        SkillCategory.AI_ML,
        ("genai", "gen ai", "generative-ai"),
        related=("Large Language Models",),
        weight=1.4,
    ),
    SkillEntry(
        "RAG",
        SkillCategory.AI_ML,
        ("retrieval augmented generation", "retrieval-augmented generation"),
        related=("Vector Databases", "Large Language Models"),
        weight=1.5,
    ),
    SkillEntry(
        "Prompt Engineering",
        SkillCategory.AI_ML,
        ("prompting",),
        related=("Large Language Models",),
    ),
    SkillEntry(
        "LLM Agents",
        SkillCategory.AI_ML,
        ("agentic ai", "ai agents", "agent frameworks", "multi-agent"),
        related=("LangGraph", "LangChain"),
        weight=1.4,
    ),
    SkillEntry("Fine-tuning", SkillCategory.AI_ML, ("finetuning", "fine tuning", "lora", "peft")),
    SkillEntry("PyTorch", SkillCategory.AI_ML, ("torch",), weight=1.2),
    SkillEntry("TensorFlow", SkillCategory.AI_ML, ("tf", "keras")),
    SkillEntry("scikit-learn", SkillCategory.AI_ML, ("sklearn", "scikit learn")),
    SkillEntry("Hugging Face", SkillCategory.AI_ML, ("huggingface", "transformers library")),
    SkillEntry("LangChain", SkillCategory.AI_ML, ("langchain",), related=("LLM Agents",)),
    SkillEntry("LangGraph", SkillCategory.AI_ML, related=("LangChain", "LLM Agents")),
    SkillEntry("LlamaIndex", SkillCategory.AI_ML, ("llama index", "gpt index"), related=("RAG",)),
    SkillEntry(
        "Vector Databases",
        SkillCategory.AI_ML,
        ("pgvector", "pinecone", "weaviate", "qdrant", "chromadb", "chroma", "faiss", "milvus"),
        weight=1.2,
    ),
    SkillEntry("Embeddings", SkillCategory.AI_ML, ("sentence transformers", "text embeddings")),
    SkillEntry("MLOps", SkillCategory.AI_ML, ("ml ops", "model deployment"), weight=1.2),
    SkillEntry("MLflow", SkillCategory.AI_ML),
    SkillEntry("Pandas", SkillCategory.AI_ML, ("pandas",)),
    SkillEntry("NumPy", SkillCategory.AI_ML, ("numpy",)),
    SkillEntry("Data Analysis", SkillCategory.AI_ML, ("data analytics", "eda")),
    SkillEntry("Statistics", SkillCategory.AI_ML, ("statistical analysis", "probability")),
    SkillEntry("Model Evaluation", SkillCategory.AI_ML, ("evals", "benchmarking", "llm evals")),
    # ---------------- frameworks / web ----------------
    SkillEntry("FastAPI", SkillCategory.FRAMEWORK, related=("Python",), weight=1.2),
    SkillEntry("Django", SkillCategory.FRAMEWORK, related=("Python",)),
    SkillEntry("Flask", SkillCategory.FRAMEWORK, related=("Python",)),
    SkillEntry("React", SkillCategory.FRAMEWORK, ("react.js", "reactjs")),
    SkillEntry("Next.js", SkillCategory.FRAMEWORK, ("nextjs", "next js"), related=("React",)),
    SkillEntry("Node.js", SkillCategory.FRAMEWORK, ("nodejs", "node"), related=("JavaScript",)),
    SkillEntry(
        "Express",
        SkillCategory.FRAMEWORK,
        ("express.js", "expressjs", "express framework"),
        ambiguous=True,
    ),
    SkillEntry("Spring Boot", SkillCategory.FRAMEWORK, ("spring", "springboot"), related=("Java",)),
    SkillEntry("REST APIs", SkillCategory.FRAMEWORK, ("rest", "restful", "rest api"), weight=1.1),
    SkillEntry("GraphQL", SkillCategory.FRAMEWORK),
    SkillEntry("gRPC", SkillCategory.FRAMEWORK),
    SkillEntry("Microservices", SkillCategory.FRAMEWORK, ("micro services",)),
    SkillEntry("Tailwind CSS", SkillCategory.FRAMEWORK, ("tailwind",)),
    SkillEntry("Streamlit", SkillCategory.FRAMEWORK),
    SkillEntry("Celery", SkillCategory.FRAMEWORK, related=("Python", "Redis")),
    SkillEntry("Pydantic", SkillCategory.FRAMEWORK, related=("Python",)),
    SkillEntry("SQLAlchemy", SkillCategory.FRAMEWORK, related=("Python", "SQL")),
    # ---------------- databases ----------------
    SkillEntry("PostgreSQL", SkillCategory.DATABASE, ("postgres", "psql"), related=("SQL",)),
    SkillEntry("MySQL", SkillCategory.DATABASE, related=("SQL",)),
    SkillEntry("MongoDB", SkillCategory.DATABASE, ("mongo", "nosql")),
    SkillEntry("Redis", SkillCategory.DATABASE, ("redis cache",)),
    SkillEntry("Elasticsearch", SkillCategory.DATABASE, ("elastic search", "opensearch")),
    SkillEntry("SQLite", SkillCategory.DATABASE, related=("SQL",)),
    SkillEntry("Snowflake", SkillCategory.DATABASE),
    SkillEntry("BigQuery", SkillCategory.DATABASE, ("big query",)),
    # ---------------- cloud ----------------
    SkillEntry(
        "AWS", SkillCategory.CLOUD, ("amazon web services", "ec2", "s3", "lambda"), weight=1.3
    ),
    SkillEntry("Azure", SkillCategory.CLOUD, ("microsoft azure", "azure openai")),
    SkillEntry("GCP", SkillCategory.CLOUD, ("google cloud", "google cloud platform", "vertex ai")),
    SkillEntry("SageMaker", SkillCategory.CLOUD, ("aws sagemaker",), related=("AWS", "MLOps")),
    SkillEntry("Serverless", SkillCategory.CLOUD, ("lambda functions", "cloud functions")),
    # ---------------- devops ----------------
    SkillEntry("Docker", SkillCategory.DEVOPS, ("containerization", "containers"), weight=1.2),
    SkillEntry("Kubernetes", SkillCategory.DEVOPS, ("k8s", "eks", "gke"), weight=1.2),
    SkillEntry("CI/CD", SkillCategory.DEVOPS, ("cicd", "continuous integration", "jenkins")),
    SkillEntry("GitHub Actions", SkillCategory.DEVOPS, ("gh actions",), related=("CI/CD", "Git")),
    SkillEntry("Terraform", SkillCategory.DEVOPS, ("infrastructure as code", "iac")),
    SkillEntry("Linux", SkillCategory.DEVOPS, ("unix", "ubuntu")),
    SkillEntry(
        "Monitoring",
        SkillCategory.DEVOPS,
        ("prometheus", "grafana", "observability", "application monitoring"),
        ambiguous=True,
    ),
    SkillEntry("Kafka", SkillCategory.DEVOPS, ("apache kafka", "event streaming")),
    SkillEntry("Airflow", SkillCategory.DEVOPS, ("apache airflow", "data pipelines")),
    SkillEntry(
        "Spark",
        SkillCategory.DEVOPS,
        ("apache spark", "pyspark", "spark sql"),
        ambiguous=True,
    ),
    # ---------------- tools / CS fundamentals ----------------
    SkillEntry("Git", SkillCategory.TOOL, ("github", "gitlab", "version control")),
    SkillEntry("Data Structures", SkillCategory.TOOL, ("dsa", "data structures and algorithms")),
    SkillEntry(
        "Algorithms", SkillCategory.TOOL, ("algorithm design",), related=("Data Structures",)
    ),
    SkillEntry("System Design", SkillCategory.TOOL, ("distributed systems", "scalability")),
    SkillEntry("Operating Systems", SkillCategory.TOOL, ("os concepts",)),
    SkillEntry("Computer Networks", SkillCategory.TOOL, ("networking", "tcp/ip")),
    SkillEntry(
        "Testing",
        SkillCategory.TOOL,
        ("unit testing", "pytest", "jest", "tdd", "automated testing", "test automation"),
        ambiguous=True,
    ),
    SkillEntry("Agile", SkillCategory.TOOL, ("scrum", "jira", "kanban")),
    # ---------------- soft skills ----------------
    SkillEntry("Communication", SkillCategory.SOFT_SKILL, ("communication skills",), weight=0.5),
    SkillEntry("Teamwork", SkillCategory.SOFT_SKILL, ("collaboration", "team player"), weight=0.5),
    SkillEntry("Problem Solving", SkillCategory.SOFT_SKILL, ("analytical skills",), weight=0.6),
    SkillEntry("Ownership", SkillCategory.SOFT_SKILL, ("self-starter", "proactive"), weight=0.5),
    SkillEntry("Leadership", SkillCategory.SOFT_SKILL, ("mentoring",), weight=0.5),
)


@dataclass
class _Index:
    by_canonical: dict[str, SkillEntry] = field(default_factory=dict)
    lookup: dict[str, str] = field(default_factory=dict)
    #: Longest-first phrases for greedy multiword matching.
    phrases: list[tuple[str, str]] = field(default_factory=list)


def _build_index() -> _Index:
    index = _Index()
    for entry in _SKILLS:
        index.by_canonical[entry.canonical] = entry
        forms = {normalize_text(a) for a in entry.aliases}
        if not entry.ambiguous:
            forms.add(normalize_text(entry.canonical))
        for form in forms:
            if form:
                index.lookup.setdefault(form, entry.canonical)
    index.phrases = sorted(index.lookup.items(), key=lambda kv: -len(kv[0]))
    return index


_INDEX = _build_index()

ALL_SKILLS: tuple[str, ...] = tuple(s.canonical for s in _SKILLS)


def canonical_skill(value: str) -> str | None:
    """Map any spelling of a skill onto its canonical name."""
    return _INDEX.lookup.get(normalize_text(value))


def skill_entry(canonical: str) -> SkillEntry | None:
    return _INDEX.by_canonical.get(canonical)


def skill_weight(canonical: str) -> float:
    entry = _INDEX.by_canonical.get(canonical)
    return entry.weight if entry else 1.0


def skill_category(canonical: str) -> SkillCategory:
    entry = _INDEX.by_canonical.get(canonical)
    return entry.category if entry else SkillCategory.OTHER


def related_skills(canonical: str) -> tuple[str, ...]:
    entry = _INDEX.by_canonical.get(canonical)
    return entry.related if entry else ()


def extract_skills(text: str, *, limit: int = 60) -> list[str]:
    """Extract canonical skills mentioned in free text.

    Uses longest-phrase-first matching on the normalised text, with word-boundary
    checks so ``"r"`` does not match inside ``"react"``.
    """
    if not text:
        return []
    haystack = f" {normalize_text(text)} "
    found: dict[str, int] = {}
    for phrase, canonical in _INDEX.phrases:
        if canonical in found:
            continue
        needle = f" {phrase} "
        position = haystack.find(needle)
        if position >= 0:
            found[canonical] = position
        if len(found) >= limit:
            break
    return sorted(found, key=lambda c: found[c])


def categorize_skills(skills: list[str]) -> dict[str, list[str]]:
    """Group canonical skills by category label, preserving input order."""
    groups: dict[str, list[str]] = {}
    for skill in skills:
        label = skill_category(skill).value.replace("_", " ").title()
        groups.setdefault(label, []).append(skill)
    return groups


# ---------------------------------------------------------------- roles
ROLE_TAXONOMY: dict[str, tuple[str, ...]] = {
    "AI Engineer": (
        "ai engineer",
        "applied ai",
        "artificial intelligence engineer",
        "ai developer",
    ),
    "ML Engineer": ("ml engineer", "machine learning engineer", "machine learning"),
    "GenAI Engineer": ("genai engineer", "generative ai engineer", "gen ai engineer"),
    "LLM Engineer": ("llm engineer", "llm developer", "foundation model engineer"),
    "Data Scientist": ("data scientist", "data science"),
    "Data Analyst": ("data analyst", "business analyst", "analytics"),
    "MLOps Engineer": ("mlops engineer", "ml platform engineer", "ml infrastructure"),
    "Software Engineer": ("software engineer", "software developer", "sde", "swe", "programmer"),
    "Backend Engineer": (
        "backend engineer",
        "back end engineer",
        "backend developer",
        "server side",
    ),
    "Frontend Engineer": (
        "frontend engineer",
        "front end engineer",
        "frontend developer",
        "ui engineer",
    ),
    "Full Stack Engineer": ("full stack", "fullstack", "full-stack engineer"),
    "Python Engineer": ("python developer", "python engineer"),
    "Data Engineer": ("data engineer", "etl developer", "data platform"),
    "DevOps Engineer": ("devops engineer", "sre", "site reliability", "platform engineer"),
    "Research Engineer": ("research engineer", "research scientist", "applied scientist"),
    "QA Engineer": ("qa engineer", "test engineer", "sdet", "quality assurance"),
}

_ROLE_LOOKUP: list[tuple[str, str]] = sorted(
    ((normalize_text(alias), role) for role, aliases in ROLE_TAXONOMY.items() for alias in aliases),
    key=lambda kv: -len(kv[0]),
)


def extract_roles(text: str) -> list[str]:
    """Identify canonical role families mentioned in a title or query."""
    if not text:
        return []
    haystack = f" {normalize_text(text)} "
    seen: list[str] = []
    for alias, role in _ROLE_LOOKUP:
        if role in seen:
            continue
        if f" {alias} " in haystack or haystack.strip().startswith(alias):
            seen.append(role)
    return seen


# ------------------------------------------------------------ locations
LOCATION_ALIASES: dict[str, tuple[str, ...]] = {
    # ---- Primary Tier-1 Tech Hubs ----
    "Bangalore": (
        "bengaluru", "banglore", "blr", "bangalore urban",
        "bangalore karnataka", "bengaluru karnataka",
        "electronic city", "whitefield", "koramangala", "manyata",
        "hebbal", "sarjapur", "marathahalli", "btm layout",
        "hsr layout", "indiranagar bangalore",
    ),
    "Pune": (
        "puna", "pimpri", "chinchwad", "hinjewadi", "magarpatta",
        "kharadi", "viman nagar", "baner", "wakad", "hadapsar",
        "pune maharashtra",
    ),
    "Hyderabad": (
        "hyd", "secunderabad", "cyberabad", "hitec city", "hitech city",
        "gachibowli", "madhapur", "kondapur", "nanakramguda",
        "hyderabad telangana", "jubilee hills", "banjara hills",
    ),
    "Mumbai": (
        "bombay", "navi mumbai", "thane", "andheri", "powai", "bkc",
        "bandra kurla", "lower parel", "vikhroli", "belapur",
        "mumbai maharashtra", "malad", "goregaon", "kurla",
    ),
    "Delhi NCR": (
        "delhi", "new delhi", "gurgaon", "gurugram", "noida",
        "ncr", "faridabad", "ghaziabad", "greater noida",
        "cyber city gurgaon", "udyog vihar", "sector 62 noida",
        "south delhi", "north delhi", "dwarka", "rohini",
    ),
    "Chennai": (
        "madras", "omr", "old mahabalipuram road", "guindy", "tidel park",
        "sholinganallur", "perungudi", "ambattur", "chennai tamil nadu",
        "taramani", "velachery",
    ),
    "Kolkata": (
        "calcutta", "salt lake", "sector v", "salt lake sector v",
        "new town", "rajarhat", "kolkata west bengal",
        "durgapur", "howrah",
    ),
    "Ahmedabad": (
        "gandhinagar", "gift city", "gift", "sg highway",
        "ahmedabad gujarat", "sg road",
    ),
    # ---- Tier-2 Emerging Tech Cities ----
    "Kochi": (
        "cochin", "ernakulam", "infopark", "infopark kochi",
        "kakkanad", "kochi kerala",
    ),
    "Jaipur": ("jaipur rajasthan", "sitapura", "malviya nagar jaipur"),
    "Indore": ("indore madhya pradesh", "rajwada indore", "super corridor"),
    "Chandigarh": (
        "chandigarh punjab", "mohali", "panchkula",
        "chandigarh tricity", "chandigarh it park",
    ),
    "Coimbatore": ("coimbatore tamil nadu", "cbe", "tidel park coimbatore"),
    "Bhubaneswar": ("bhubaneswar odisha", "bbsr", "infocity bhubaneswar"),
    "Nagpur": ("nagpur maharashtra", "mihan nagpur"),
    "Lucknow": ("lucknow uttar pradesh", "lko", "gomti nagar"),
    "Visakhapatnam": ("vizag", "vishakhapatnam", "visakhapatnam andhra"),
    "Mysore": ("mysuru", "mysore karnataka", "infosys mysore"),
    "Thiruvananthapuram": (
        "trivandrum", "technopark", "technopark thiruvananthapuram",
        "tvpm",
    ),
    "Bhopal": ("bhopal madhya pradesh",),
    # ---- Remote / Pan-India ----
    "Remote": (
        "work from home", "wfh", "anywhere", "fully remote",
        "remote india", "pan india", "pan-india", "india remote",
        "work from anywhere",
    ),
}

_LOCATION_LOOKUP: list[tuple[str, str]] = sorted(
    [(normalize_text(city), city) for city in LOCATION_ALIASES]
    + [
        (normalize_text(alias), city)
        for city, aliases in LOCATION_ALIASES.items()
        for alias in aliases
    ],
    key=lambda kv: -len(kv[0]),
)

INDIA_TOKENS = frozenset({
    "india", "bharat", "indian",
    # common job-posting short forms
    "blr", "hyd", "mum", "del", "pun", "che", "kol",
    # major tech-park names that only appear in Indian postings
    "infopark", "hitec", "cyberabad", "hinjewadi", "manyata",
    "tidel", "saltlake", "whitefield", "koramangala", "gachibowli",
    "gift",
})


def canonical_location(value: str) -> str:
    """Map a raw location string onto a canonical Indian metro (or itself)."""
    if not value:
        return ""
    haystack = f" {normalize_text(value)} "
    for alias, city in _LOCATION_LOOKUP:
        if f" {alias} " in haystack:
            return city
    return normalize_text(value).title()


def extract_locations(text: str) -> list[str]:
    if not text:
        return []
    haystack = f" {normalize_text(text)} "
    found: list[str] = []
    for alias, city in _LOCATION_LOOKUP:
        if city in found:
            continue
        if f" {alias} " in haystack:
            found.append(city)
    return found
