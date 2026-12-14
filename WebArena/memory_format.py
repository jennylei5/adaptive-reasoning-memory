"""Parse complete Markdown items without changing the extraction prompt."""
import re

def normalize_memory_labels(text):
    """Restore omitted field labels only in an unambiguous three-field layout.

    All strategy wording is preserved. Missing or ambiguous fields still fail
    the ordinary validator; no title/content is invented.
    """
    text = re.sub(r"(?mi)^(##[ \t]+)(title|description|content)\b",
                  lambda match: match.group(1) + match.group(2).capitalize(), text)
    starts = list(re.finditer(r"(?m)^#\s+Memory Item\s+\d+\s*$", text))
    pieces, cursor = [], 0
    for index, match in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(text)
        block = text[match.start():end]
        if not re.search(r"(?m)^##\s+Title\b", block):
            description = re.search(r"(?m)^##\s+Description\b", block)
            if description:
                titles = list(re.finditer(r"(?m)^##[ \t]+([^\r\n]+)", block[:description.start()]))
                if (len(titles) == 1 and titles[0].group(1).strip()
                        and not re.match(r"(?:Title|Description|Content)\b", titles[0].group(1), re.I)):
                    title = titles[0]
                    block = block[:title.start(1)] + "Title " + block[title.start(1):]
        if not re.search(r"(?m)^##\s+Content\b", block):
            headings = list(re.finditer(r"(?m)^##[ \t]+([^\r\n]+)", block))
            if len(headings) == 3:
                first, second, third = headings
                description_text = re.sub(r"^Description\b", "", second.group(1)).strip(" :\t")
                if (re.match(r"Title\b", first.group(1))
                        and re.match(r"Description\b", second.group(1)) and description_text
                        and not block[second.end():third.start()].strip()
                        and not re.match(r"(?:Title|Description|Content)\b", third.group(1), re.I)):
                    block = block[:third.start(1)] + "Content " + block[third.start(1):]
        pieces += [text[cursor:match.start()], block]
        cursor = end
    return "".join(pieces) + text[cursor:] if starts else text

def parse_memory_items(text, max_items=3):
    text = text.strip()
    fence = chr(96) * 3
    if text.startswith(fence):
        text = re.sub(rf"^{fence}\w*\s*\n", "", text)
        text = re.sub(rf"\n{fence}\s*$", "", text)
    text = normalize_memory_labels(text)
    starts = list(re.finditer(r"(?m)^#\s+Memory Item\s+\d+\s*$", text))
    if not starts or len(starts) > max_items:
        raise ValueError(f"Expected 1..{max_items} complete '# Memory Item n' blocks.")
    items = []
    for index, match in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(text)
        item = text[match.start():end].strip()
        for heading in ("Title", "Description", "Content"):
            if not re.search(rf"(?m)^##\s+{heading}\b", item):
                raise ValueError(f"Memory item is missing {heading}.")
        items.append(item)
    return items

