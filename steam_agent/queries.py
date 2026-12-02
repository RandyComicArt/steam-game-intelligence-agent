"""SQL used by the non-agent pages (Explorer, Analytics, Manage Data).

Every function returns (sql, params) so pages can show the SQL they run.
All values go through bound parameters, never string formatting.
"""
from __future__ import annotations

PCT_POSITIVE = (
    "ROUND(100.0 * g.positive_reviews "
    "/ NULLIF(g.positive_reviews + g.negative_reviews, 0), 1)"
)

SORT_OPTIONS = {
    "Most positive reviews": "g.positive_reviews DESC",
    "Highest % positive": "pct_positive DESC NULLS LAST, g.positive_reviews DESC",
    "Lowest price": "g.price ASC, g.positive_reviews DESC",
    "Highest price": "g.price DESC",
    "Newest": "g.release_date DESC NULLS LAST",
    "Highest peak players": "g.peak_ccu DESC",
    "Name (A-Z)": "g.name ASC",
}

# (relationship table, value column) for each many-to-many classification.
_LINKS = {
    "genres": ("has_genre", "genre_name"),
    "categories": ("has_category", "category_name"),
    "tags": ("has_tag", "tag_name"),
}


def search_games(
    name: str = "",
    genres: list[str] | None = None,
    categories: list[str] | None = None,
    tags: list[str] | None = None,
    windows: bool = False,
    mac: bool = False,
    linux: bool = False,
    max_price: float | None = None,
    min_positive: int = 0,
    min_pct_positive: int = 0,
    year_from: int | None = None,
    year_to: int | None = None,
    language: str | None = None,
    full_audio: bool = False,
    sort: str = "Most positive reviews",
    limit: int = 100,
) -> tuple[str, dict]:
    where: list[str] = []
    params: dict = {"limit": limit}

    if name.strip():
        where.append("g.name ILIKE %(name)s")
        params["name"] = f"%{name.strip()}%"
    selected = {"genres": genres, "categories": categories, "tags": tags}
    for kind, values in selected.items():
        table, col = _LINKS[kind]
        for i, value in enumerate(values or []):
            key = f"{kind}_{i}"
            where.append(
                f"EXISTS (SELECT 1 FROM {table} x WHERE x.app_id = g.app_id "
                f"AND x.{col} = %({key})s)"
            )
            params[key] = value
    for flag, col in ((windows, "windows"), (mac, "mac"), (linux, "linux")):
        if flag:
            where.append(f"g.{col} = TRUE")
    if max_price is not None:
        where.append("g.price <= %(max_price)s")
        params["max_price"] = max_price
    if min_positive:
        where.append("g.positive_reviews >= %(min_positive)s")
        params["min_positive"] = min_positive
    if min_pct_positive:
        where.append(
            "g.positive_reviews + g.negative_reviews > 0 AND "
            "100.0 * g.positive_reviews / (g.positive_reviews + g.negative_reviews) "
            ">= %(min_pct)s"
        )
        params["min_pct"] = min_pct_positive
    if year_from is not None:
        where.append("g.release_date >= make_date(%(year_from)s, 1, 1)")
        params["year_from"] = year_from
    if year_to is not None:
        where.append("g.release_date <= make_date(%(year_to)s, 12, 31)")
        params["year_to"] = year_to
    if language:
        audio = " AND s.full_audio = TRUE" if full_audio else ""
        where.append(
            "EXISTS (SELECT 1 FROM supports s WHERE s.app_id = g.app_id "
            f"AND s.language_name = %(language)s{audio})"
        )
        params["language"] = language

    where_sql = ("WHERE " + "\n  AND ".join(where)) if where else ""
    order = SORT_OPTIONS.get(sort, SORT_OPTIONS["Most positive reviews"])
    sql = f"""
SELECT g.app_id, g.name, g.release_date, g.price,
       {PCT_POSITIVE} AS pct_positive,
       g.positive_reviews, g.negative_reviews, g.peak_ccu,
       g.windows, g.mac, g.linux
FROM game g
{where_sql}
ORDER BY {order}
LIMIT %(limit)s""".strip()
    return sql, params


def game_row(app_id: int) -> tuple[str, dict]:
    return "SELECT * FROM game WHERE app_id = %(app_id)s", {"app_id": app_id}


def game_links(app_id: int) -> dict[str, tuple[str, dict]]:
    """Queries for everything related to one game through the relationship tables."""
    p = {"app_id": app_id}
    return {
        "developers": (
            "SELECT d.name FROM develops dv JOIN developer d "
            "ON d.developer_id = dv.developer_id WHERE dv.app_id = %(app_id)s ORDER BY 1", p),
        "publishers": (
            "SELECT p.name FROM publishes pb JOIN publisher p "
            "ON p.publisher_id = pb.publisher_id WHERE pb.app_id = %(app_id)s ORDER BY 1", p),
        "genres": ("SELECT genre_name FROM has_genre WHERE app_id = %(app_id)s ORDER BY 1", p),
        "categories": (
            "SELECT category_name FROM has_category WHERE app_id = %(app_id)s ORDER BY 1", p),
        "tags": ("SELECT tag_name FROM has_tag WHERE app_id = %(app_id)s ORDER BY 1", p),
        "languages": (
            "SELECT language_name FROM supports WHERE app_id = %(app_id)s ORDER BY 1", p),
        "full_audio_languages": (
            "SELECT language_name FROM supports WHERE app_id = %(app_id)s "
            "AND full_audio = TRUE ORDER BY 1", p),
    }


def similar_games(app_id: int, max_price: float | None = None, limit: int = 20) -> tuple[str, dict]:
    """Games ranked by how many genres, tags and categories they share with one game."""
    params: dict = {"app_id": app_id, "limit": limit}
    price = ""
    if max_price is not None:
        price = "WHERE g.price <= %(max_price)s"
        params["max_price"] = max_price
    sql = f"""
WITH shared AS (
    SELECT o.app_id, 'genre' AS kind
    FROM has_genre t JOIN has_genre o ON o.genre_name = t.genre_name
    WHERE t.app_id = %(app_id)s AND o.app_id <> %(app_id)s
    UNION ALL
    SELECT o.app_id, 'tag'
    FROM has_tag t JOIN has_tag o ON o.tag_name = t.tag_name
    WHERE t.app_id = %(app_id)s AND o.app_id <> %(app_id)s
    UNION ALL
    SELECT o.app_id, 'category'
    FROM has_category t JOIN has_category o ON o.category_name = t.category_name
    WHERE t.app_id = %(app_id)s AND o.app_id <> %(app_id)s
),
score AS (
    SELECT app_id,
           COUNT(*) FILTER (WHERE kind = 'genre')    AS shared_genres,
           COUNT(*) FILTER (WHERE kind = 'tag')      AS shared_tags,
           COUNT(*) FILTER (WHERE kind = 'category') AS shared_categories,
           COUNT(*)                                  AS shared_total
    FROM shared
    GROUP BY app_id
)
SELECT g.app_id, g.name, g.price, {PCT_POSITIVE} AS pct_positive,
       g.positive_reviews, s.shared_genres, s.shared_tags,
       s.shared_categories, s.shared_total
FROM score s JOIN game g ON g.app_id = s.app_id
{price}
ORDER BY s.shared_total DESC, g.positive_reviews DESC
LIMIT %(limit)s""".strip()
    return sql, params


# ---------------------------------------------------------------- analytics

def developer_leaderboard(min_games: int = 10, limit: int = 50) -> tuple[str, dict]:
    sql = """
SELECT d.name AS developer,
       COUNT(*) AS games,
       ROUND(AVG(100.0 * g.positive_reviews
                 / NULLIF(g.positive_reviews + g.negative_reviews, 0)), 1) AS avg_pct_positive,
       SUM(g.positive_reviews + g.negative_reviews) AS total_reviews
FROM developer d
JOIN develops dv ON dv.developer_id = d.developer_id
JOIN game g ON g.app_id = dv.app_id
GROUP BY d.developer_id, d.name
HAVING COUNT(*) >= %(min_games)s
ORDER BY avg_pct_positive DESC NULLS LAST, games DESC
LIMIT %(limit)s""".strip()
    return sql, {"min_games": min_games, "limit": limit}


def common_tags(
    genre: str, year_from: int, language: str | None, full_audio: bool, limit: int = 20
) -> tuple[str, dict]:
    params: dict = {"genre": genre, "year_from": year_from, "limit": limit}
    lang_join = ""
    if language:
        audio = " AND s.full_audio = TRUE" if full_audio else ""
        lang_join = (
            "JOIN supports s ON s.app_id = g.app_id "
            f"AND s.language_name = %(language)s{audio}"
        )
        params["language"] = language
    sql = f"""
SELECT ht.tag_name AS tag, COUNT(DISTINCT g.app_id) AS game_count
FROM game g
JOIN has_genre hg ON hg.app_id = g.app_id
JOIN has_tag ht ON ht.app_id = g.app_id
{lang_join}
WHERE hg.genre_name = %(genre)s
  AND g.release_date >= make_date(%(year_from)s, 1, 1)
GROUP BY ht.tag_name
ORDER BY game_count DESC
LIMIT %(limit)s""".strip()
    return sql, params


def hidden_gems(
    genre: str, min_pct: int, min_reviews: int, max_owners: int, limit: int = 50
) -> tuple[str, dict]:
    sql = f"""
SELECT g.app_id, g.name, g.price, {PCT_POSITIVE} AS pct_positive,
       g.positive_reviews + g.negative_reviews AS total_reviews,
       g.estimated_owners_min, g.estimated_owners_max
FROM game g
JOIN has_genre hg ON hg.app_id = g.app_id
WHERE hg.genre_name = %(genre)s
  AND g.positive_reviews + g.negative_reviews >= %(min_reviews)s
  AND 100.0 * g.positive_reviews
      / NULLIF(g.positive_reviews + g.negative_reviews, 0) >= %(min_pct)s
  AND g.estimated_owners_max <= %(max_owners)s
ORDER BY pct_positive DESC, total_reviews DESC
LIMIT %(limit)s""".strip()
    return sql, {
        "genre": genre, "min_pct": min_pct, "min_reviews": min_reviews,
        "max_owners": max_owners, "limit": limit,
    }


def releases_per_year() -> tuple[str, dict]:
    sql = """
SELECT EXTRACT(YEAR FROM release_date)::int AS year, COUNT(*) AS games_released
FROM game
WHERE release_date IS NOT NULL
GROUP BY 1
ORDER BY 1""".strip()
    return sql, {}


def genre_summary() -> tuple[str, dict]:
    sql = """
SELECT hg.genre_name AS genre,
       COUNT(*) AS games,
       ROUND(AVG(g.price), 2) AS avg_price,
       ROUND(AVG(100.0 * g.positive_reviews
                 / NULLIF(g.positive_reviews + g.negative_reviews, 0)), 1) AS avg_pct_positive
FROM has_genre hg
JOIN game g ON g.app_id = hg.app_id
GROUP BY hg.genre_name
ORDER BY games DESC""".strip()
    return sql, {}
