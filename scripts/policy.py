"""Terminology policy: naming rules, fixed translations and forbidden variants."""
from __future__ import annotations

import re
import tomllib
import unicodedata
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
DEFAULT_POLICY = SKILL / "data" / "policy.toml"
DASH = r"[\s\u2010-\u2015-]*"
CJK = r"\u4e00-\u9fff"
ABBREV = re.compile(rf"(?<![A-Za-z0-9])([A-Z][A-Z0-9]{{1,5}})(?=[{CJK}])")
DECIMAL = re.compile(r"(?<=\d)。(?=\d)")


def normalize_key(text):
    return re.sub(r"[\s\-\u2010-\u2015]+", " ", unicodedata.normalize("NFKC", text).casefold()).strip()


def _loose(text):
    """Match a name regardless of dash or space style."""
    parts = [re.escape(part) for part in re.split(r"[\s\-\u2010-\u2015]+", text.strip()) if part]
    return re.compile(DASH.join(parts))


class Policy:
    def __init__(self, data):
        self.style = data.get("style", {})
        self.naming = data.get("naming", [])
        self.keep = data.get("keep", {}).get("abbrev", [])
        self.fixed = {normalize_key(k): v for k, v in data.get("fixed", {}).items()}
        self.forbidden = data.get("forbidden", {})
        self.generic = {normalize_key(word) for word in data.get("generic", {}).get("words", [])}
        self.max_terms = data.get("limits", {}).get("max_terms", 30)
        self._forbidden_patterns = [(re.compile(r"(?<![第\d])" + _loose(bad).pattern), bad, good)
                                    for bad, good in
                                    sorted(self.forbidden.items(), key=lambda item: -len(item[0]))]
        self._naming_patterns = []
        for rule in self.naming:
            forms = [_loose(rule["full_en"])]
            if rule.get("full_zh"):
                forms.append(_loose(rule["full_zh"]))
            self._naming_patterns.append((rule, forms))

    def fixed_target(self, term):
        return self.fixed.get(normalize_key(term))

    def is_generic(self, term):
        """Terms whose translation depends on context; never injected or checked."""
        return normalize_key(term) in self.generic

    def normalize_target(self, text):
        """Rewrite a glossary target so it cannot contradict the policy."""
        for pattern, _, good in self._forbidden_patterns:
            text = pattern.sub(good, text)
        for rule, forms in self._naming_patterns:
            for form in forms:
                text = form.sub(rule["abbr"], text)
        if self.style.get("latin_cjk_space", True):
            text = ABBREV.sub(r"\1 ", text)
        return re.sub(r"[ \t]{2,}", " ", text).strip()

    def violations(self, text):
        """Forbidden variants and missing abbreviation spacing found in a translation."""
        found = []
        for pattern, bad, good in self._forbidden_patterns:
            if pattern.search(text):
                found.append({"kind": "forbidden", "found": bad, "expected": good})
        if self.style.get("latin_cjk_space", True):
            for match in ABBREV.finditer(text):
                # ABBREV only matches when a CJK character follows, so a hit here means no space.
                found.append({"kind": "spacing", "found": match.group(0) + text[match.end()],
                              "expected": match.group(1) + " " + text[match.end()]})
        if self.style.get("decimal_point", True):
            for match in DECIMAL.finditer(text):
                found.append({"kind": "decimal", "found": match.group(0),
                              "expected": match.group(0).replace("。", ".")})
        return found

    def naming_forms(self):
        """Regexes for the first-occurrence and short forms of each naming rule."""
        return [(rule, _loose(rule["first"]), _loose(rule["short"])) for rule in self.naming]

    def full_forms(self):
        """Regexes for the spelled-out name of each naming rule."""
        return [(rule, _loose(rule["full_zh"] or rule["full_en"])) for rule in self.naming]

    def prompt_block(self):
        naming = "、".join(f"「{rule['first']}」" for rule in self.naming)
        short = "/".join(rule["abbr"] for rule in self.naming)
        keep = "/".join(self.keep)
        groups = {}
        for key, value in self.fixed.items():
            groups.setdefault(value, []).append(key)
        fixed = "、".join(f"{'/'.join(keys)}={value}" for value, keys in groups.items())
        forbidden = "/".join(self.forbidden)
        rules = [f"三大不稳定性首次写{naming}，其后只写 {short} 不稳定性，原文 {keep} 保留。",
                 f"固定译名 {fixed}；禁用 {forbidden}；缩写与中文间加一个空格。"]
        if self.style.get("title_english_names"):
            english = "、".join(rule["full_en"] for rule in self.naming)
            rules.append(f"书名页、目录和章节标题里，三大不稳定性一律保留英文原名 {english}，不译成中文。")
        if self.style.get("decimal_point", True):
            rules.append("数字和公式里的小数点一律写英文句点「.」（如 A = 0.3、0.15），不得写成「。」。")
        return "\n".join(["术语策略（优先于术语表）："]
                         + [f"{index}. {rule}" for index, rule in enumerate(rules, 1)])


def load(path=None):
    with Path(path or DEFAULT_POLICY).open("rb") as stream:
        return Policy(tomllib.load(stream))
