import json
import re
import time
import requests
from collections import defaultdict

BASE_URL = "https://www.qbreader.org/api"

COMMON_WORDS = {
    "the", "and", "for", "with", "from", "into", "onto", "over", "under",
    "this", "that", "these", "those", "his", "her", "their", "its", "man",
    "men", "woman", "women", "book", "story", "novel", "poem", "poems",
    "life", "death", "love", "war", "time", "day", "days", "night", "world",
    "house", "city", "town", "king", "queen", "son", "daughter", "brother",
    "sister", "father", "mother", "old", "new", "great", "little", "long",
    "short", "first", "last", "one", "two", "three", "part", "tale", "tales", #adding more because "death" is stupid
    "death",
}


def clean_answer(raw_answer: str) -> str:
    """Normalize an answerline so variations of the same answer map to one node."""
    cleaned = re.sub(r"\[[^\]]*\]", "", raw_answer)
    cleaned = re.sub(r"\([^)]*\)", "", cleaned)
    cleaned = re.split(r"[;/]", cleaned)[0]
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def build_match_terms(label: str) -> list[str]:
    """Generate full label and last name/distinctive non-first-name tokens for matching."""
    terms = set()
    base = label.lower().strip()
    tokens = re.findall(r"[a-z0-9']+", base)

    # Only add the full phrase if it isn't just a single common word like "death"
    if len(base) >= 4 and not (len(tokens) == 1 and tokens[0] in COMMON_WORDS):
        terms.add(base)

    # if 2 <= len(tokens) <= 3:
    #     if len(tokens[-1]) >= 4 and tokens[-1] not in COMMON_WORDS:
    #         terms.add(tokens[-1])

    return sorted(terms, key=len, reverse=True)


def term_in_text(term: str, text_lower: str) -> bool:
    """Match term as a whole word/phrase rather than an accidental substring."""
    pattern = r"(?<![a-z0-9'])" + re.escape(term) + r"(?![a-z0-9'])"
    return re.search(pattern, text_lower) is not None


def get_top_answers(category="Literature", limit=25):
    params = {
        "category": category,
        "limit": limit,
        "questionType": "tossup",
    }
    res = requests.get(f"{BASE_URL}/frequency-list", params=params, timeout=15)
    res.raise_for_status()
    return res.json().get("frequencyList", [])

ALL_CATEGORIES = [
    "Literature",
    "History",
    "Science",
    "Fine Arts",
    "Religion",
    "Mythology",
    "Philosophy",
    "Social Science",
    "Current Events",
    "Geography",
    "Other Academic",
    #"Trash",
]

def get_top_answers_all_categories(limit=50):
    combined = {}
    for cat in ALL_CATEGORIES:
        params = {
            "category": cat,
            "limit": limit,
            "questionType": "tossup",
        }
        res = requests.get(f"{BASE_URL}/frequency-list", params=params, timeout=15)
        res.raise_for_status()
        for item in res.json().get("frequencyList", []):
            ans = item.get("answer", "")
            cnt = item.get("count", item.get("frequency", 0))
            if not ans:
                continue
            key = ans.lower()
            if key not in combined:
                combined[key] = {
                    "answer": ans,
                    "count": cnt,
                    "category_counts": {cat: cnt},
                }
            else:
                combined[key]["count"] += cnt
                cat_counts = combined[key]["category_counts"]
                cat_counts[cat] = cat_counts.get(cat, 0) + cnt
        time.sleep(0.1)

    results = []
    for entry in combined.values():
        top_category = max(entry["category_counts"].items(), key=lambda pair: pair[1])[0]
        results.append({
            "answer": entry["answer"],
            "count": entry["count"],
            "category": top_category,
            "category_counts": entry["category_counts"],
        })

    return sorted(results, key=lambda x: x["count"], reverse=True)


def matching_sentences(terms: list[str], tossup_text: str) -> list[str]:
    """Return sentences from tossup_text that match any term in terms."""
    sentences = re.split(r"(?<=[.!?])\s+", tossup_text.strip())
    hits = []
    for sent in sentences:
        sent_clean = sent.strip()
        if not sent_clean:
            continue
        sent_lower = sent_clean.lower()
        if any(term_in_text(term, sent_lower) for term in terms):
            hits.append(sent_clean)
    return hits


def get_tossups_for_answer(answer: str, max_return=15):
    params = {
        "q": answer,
        "searchType": "answer",
        "questionType": "tossup",
        #"categories": "Literature",
        "maxReturnLength": max_return,
    }
    res = requests.get(f"{BASE_URL}/query", params=params, timeout=15)
    res.raise_for_status()
    payload = res.json()
    tossup_block = payload.get("tossups", [])

    if isinstance(tossup_block, list):
        return tossup_block
    if isinstance(tossup_block, dict):
        return tossup_block.get("questionArray", [])
    return []


def main():
    freq_items = get_top_answers_all_categories(limit=2000)
    print(f"[DEBUG] Raw frequency items returned: {len(freq_items)}")

    min_node_frequency = 15

    merged_answers = {}
    for item in freq_items:

        freq = item.get("count", 0)
        cat = item.get("category", "work")

        if freq <= min_node_frequency:
            continue

        canon_label = clean_answer(item.get("answer", ""))
        if not canon_label:
            continue
        key = canon_label.lower()
        
        if key not in merged_answers:
            merged_answers[key] = {
                "id": key,
                "label": canon_label,
                "frequency": freq,
                "category": cat,
                "raw_queries": [item["answer"]],
                "match_terms": build_match_terms(canon_label),
            }
        else:
            merged_answers[key]["frequency"] = max(merged_answers[key]["frequency"], freq)
            if item["answer"] not in merged_answers[key]["raw_queries"]:
                merged_answers[key]["raw_queries"].append(item["answer"])

    print(f"[DEBUG] Merged unique nodes: {len(merged_answers)}")

    nodes_by_id = {}
    tossup_texts_by_node = {}
    total_tossups_fetched = 0

    for node_id, info in merged_answers.items():
        collected_texts = []
        sample_clues = []

        for q_str in info["raw_queries"]:
            tossups = get_tossups_for_answer(q_str, max_return=10)
            total_tossups_fetched += len(tossups)
            for t in tossups:
                text = t.get("question_sanitized", "")
                if text:
                    collected_texts.append(text) #TODO: check this line if something is wrong
                    if len(sample_clues) < 2:
                        sample_clues.append(text[:220] + ("..." if len(text) > 220 else ""))
            time.sleep(0.1)

        # print(
        #     f"[DEBUG] Node '{info['label']}' -> {len(collected_texts)} tossups, "
        #     f"terms={info['match_terms'][:4]}"
        # )

        nodes_by_id[node_id] = {
            "data": {
                "id": node_id,
                "label": info["label"],
                "type": info.get("category", "work"),
                "frequency": info["frequency"],
                "desc": " | ".join(sample_clues) or "No sample clues fetched.",
            }
        }
        tossup_texts_by_node[node_id] = collected_texts

    print(f"[DEBUG] Total tossup texts collected across all nodes: {total_tossups_fetched}")

    min_occurrences = 2  # Add edge only if match count is strictly greater than 2 (i.e. 3+)

    connections_by_node = defaultdict(list)
    edges = []

    for source_id, texts in tossup_texts_by_node.items():
        source_label = nodes_by_id[source_id]["data"]["label"]
        for target_id, target_info in merged_answers.items():
            if source_id == target_id:
                continue

            match_count = 0
            matched_terms = set()
            evidence_sentences = []

            for q_text in texts:
                sents = matching_sentences(target_info["match_terms"], q_text)
                if sents:
                    match_count += 1
                    for term in target_info["match_terms"]:
                        if any(term_in_text(term, s.lower()) for s in sents):
                            matched_terms.add(term)
                    for s in sents:
                        if len(evidence_sentences) < 3 and s not in evidence_sentences:
                            evidence_sentences.append(s)

            if match_count > min_occurrences:
                target_label = target_info["label"]
                quote_text = "\n\n\n".join(f'{s}' for s in evidence_sentences)
                edges.append({
                    "data": {
                        "source": source_id,
                        "target": target_id,
                        "label": "",
                        "weight": match_count,
                        "desc": (
                            f"{target_info['label']} appears in {match_count} tossups "
                            f"for {source_label}. \n\nSentences: {quote_text}."
                        ),
                    }
                })
                connections_by_node[source_id].append((target_label, match_count))
                connections_by_node[target_id].append((source_label, match_count))

    top_n = 5
    for node_id, node_obj in nodes_by_id.items():
        conns = connections_by_node.get(node_id, [])
        # Sort highest match count first, then alphabetically
        conns.sort(key=lambda pair: (-pair[1], pair[0]))

        if conns:
            top_text = ", ".join(f"{label} ({count})" for label, count in conns[:top_n])
            node_obj["data"]["desc"] = f"Top connections: {top_text}"
        else:
            node_obj["data"]["desc"] = "No strong connections above the threshold."

    output = {"elements": list(nodes_by_id.values()) + edges}
    with open("lit_graph.json", "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)

    print(f"[DEBUG] Saved {len(nodes_by_id)} unique nodes and {len(edges)} edges to lit_graph.json")


if __name__ == "__main__":
    main()