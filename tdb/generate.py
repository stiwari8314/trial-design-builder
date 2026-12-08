"""Populate step: an LLM reads the protocol and returns the five datasets as JSON, each row with a source quote."""
from __future__ import annotations

import json
import os
from pathlib import Path

from .spec import ORDER, REQ_TS

PROMPT = """You are an SDTM programmer. Build the SDTM Trial Design datasets TS, TA, TE, TV and TI from the protocol below, following the SDTM Implementation Guide.

Rules:
- Use only information stated in the protocol. Never invent values.
- Every row needs "src": an exact quote copied character for character from the protocol (a sentence or list item, or a contiguous part of one) that supports the row.
- If a TS parameter is not stated, give TSVAL "" and a null flavor in TSVALNF (for example PINF for no upper age limit) and src "".
- Use CDISC Controlled Terminology values in upper case where a codelist applies (for example TPHASE "PHASE II TRIAL", TBLIND "DOUBLE BLIND", TCNTRL "PLACEBO", INTMODEL "PARALLEL", STYPE "INTERVENTIONAL", SEXPOP "BOTH", ROUTE "TRANSDERMAL", DOSFRQ "QD", EPOCH "SCREENING"/"TREATMENT"/"FOLLOW-UP", IECAT "INCLUSION"/"EXCLUSION").
- Durations (LENGTH, AGEMIN, AGEMAX, TEDUR) are ISO 8601, for example P26W or P50Y.
- Include these TS parameters when the protocol supports them: {req}, plus ROUTE, DOSE, DOSU, DOSFRQ. One row per value; repeat TSPARMCD for multiple values.
- ETCD, TSPARMCD and IETESTCD are at most 8 characters. ARMCD at most 20. TAETORD starts at 1 within each arm. Every ETCD used in TA must be defined in TE.
- TABRANCH and TATRANS describe randomization branches and transitions; TVENRL is the visit end rule; IESCAT is a subcategory such as a disease-specific group. Leave them "" when the protocol says nothing.

Return only JSON, no prose, in this shape:
{{"studyid":"...","TS":[{{"TSPARMCD":"","TSPARM":"","TSVAL":"","TSVALNF":"","src":""}}],
"TA":[{{"ARMCD":"","ARM":"","TAETORD":1,"ETCD":"","ELEMENT":"","TABRANCH":"","TATRANS":"","EPOCH":"","src":""}}],
"TE":[{{"ETCD":"","ELEMENT":"","TESTRL":"","TEENRL":"","TEDUR":"","src":""}}],
"TV":[{{"VISITNUM":1,"VISIT":"","VISITDY":1,"TVSTRL":"","TVENRL":"","src":""}}],
"TI":[{{"IETESTCD":"","IETEST":"","IECAT":"","IESCAT":"","src":""}}]}}
Use studyid "STUDY01" unless the protocol gives a study identifier.

Protocol:
\"\"\"
{text}
\"\"\""""


def build_prompt(protocol_text: str) -> str:
    return PROMPT.format(req=", ".join(REQ_TS), text=protocol_text)


def json_from(text: str) -> dict:
    """The first-to-last brace span of a model reply, parsed."""
    s, e = text.find("{"), text.rfind("}")
    if s < 0 or e < s:
        raise ValueError("The model did not return JSON.")
    return json.loads(text[s:e + 1])


def parse_json(text: str) -> dict:
    """Pull the JSON object out of the model's reply and normalize it to the five datasets."""
    s, e = text.find("{"), text.rfind("}")
    if s < 0 or e < s:
        raise ValueError("The model did not return JSON.")
    o = json.loads(text[s:e + 1])
    out = {"studyid": str(o.get("studyid") or "STUDY01")}
    for d in ORDER:
        rows = o.get(d) or []
        out[d] = [{k: ("" if v is None and k != "VISITDY" else v) for k, v in r.items()} for r in rows if isinstance(r, dict)]
    return out


class ClaudeGenerator:
    """Calls Claude through the Anthropic SDK. Needs ANTHROPIC_API_KEY (or `ant auth login`)."""

    def __init__(self, model: str | None = None, effort: str = "high"):
        import anthropic

        self.client = anthropic.Anthropic()
        self.model = model or os.environ.get("TDB_MODEL", "claude-opus-5-5")
        self.effort = effort

    def __call__(self, prompt: str, images: list[bytes] | None = None) -> str:
        """Send the prompt, with optional PNG images placed before it (Claude vision), and return the text reply."""
        import base64

        import anthropic

        content = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(b).decode()}}
                   for b in images or []] + [{"type": "text", "text": prompt}]
        try:
            # Streaming avoids HTTP timeouts on long protocols; the server-side fallback re-runs a declined request on another model.
            with self.client.beta.messages.stream(
                model=self.model,
                max_tokens=64000,
                output_config={"effort": self.effort},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                messages=[{"role": "user", "content": content}],
            ) as stream:
                msg = stream.get_final_message()
        except anthropic.AuthenticationError as e:
            raise RuntimeError("Claude rejected the API key. Set ANTHROPIC_API_KEY.") from e
        except anthropic.RateLimitError as e:
            raise RuntimeError("Rate limited by the Claude API. Wait a minute and try again.") from e
        except anthropic.APIConnectionError as e:
            raise RuntimeError("Could not reach the Claude API. Check your network.") from e
        if msg.stop_reason == "refusal":
            raise RuntimeError("Claude declined this request.")
        if msg.stop_reason == "max_tokens":
            raise RuntimeError("The reply was cut off. Use a smaller page range.")
        return "".join(b.text for b in msg.content if b.type == "text")


class ReplayGenerator:
    """Returns a saved JSON answer instead of calling a model. Used for tests, demos and offline runs."""

    def __init__(self, path: str | Path):
        self.text = Path(path).read_text(encoding="utf-8")

    def __call__(self, prompt: str, images=None) -> str:
        return self.text


def generate(protocol_text: str, generator=None) -> dict:
    """Run the populate step and return {"studyid", "TS", "TA", "TE", "TV", "TI"}."""
    generator = generator or ClaudeGenerator()
    return parse_json(generator(build_prompt(protocol_text)))
