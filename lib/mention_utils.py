"""Helpers for building GroupMe mention attachments."""


def build_mentions_payload(user_ids, group_name, prefix_text: str = ""):
    if not user_ids:
        if prefix_text:
            return {"text": f"{prefix_text}\n\nNo '{group_name}' are configured in mentions.yaml."}
        return {"text": f"No '{group_name}' are configured in mentions.yaml."}

    text_parts = []
    loci = []
    prefix = str(prefix_text or "").strip()
    if prefix:
        prefix = prefix + "\n\n"
    offset = len(prefix)
    for _ in user_ids:
        marker = "@"
        text_parts.append(marker)
        loci.append([offset, len(marker)])
        offset += len(marker) + 1

    return {
        "text": prefix + " ".join(text_parts),
        "attachments": [
            {"type": "mentions", "user_ids": user_ids, "loci": loci}
        ],
    }
