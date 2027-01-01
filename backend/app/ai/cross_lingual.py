"""Deterministic cross-lingual query expansion (HI / Hinglish / MR).

Root cause of the Hindi "no evidence" refusal: SOP/template chunks
are indexed in English, while BM25 and the mock embedding are purely
lexical. A Devanagari question shares ZERO tokens with an English
chunk, so BM25 = 0 and the relevance gate (AI_MIN_SCORE) refuses
before the LLM is ever called — even when the answer is in the
corpus. Real bge-m3 is multilingual and should bridge some of this,
but its cross-lingual cosine on short shop-floor questions vs SOP
prose is unverified on the plant machine and must not be the only
bridge.

Fix: query-side expansion only (no reindex, no chunk changes, RBAC
prefilter untouched). Hindi (Devanagari), Marathi (Devanagari) and
Hinglish (Roman) quality-domain terms map to the English SOP terms
the corpus actually uses; the expanded text feeds BOTH the BM25
query tokens and the embedding input, so expanded terms retrieve
through the existing gate — the gate itself is NOT lowered.

Precision rules:
- Only quality/manufacturing domain terms map. Question words
  (क्या/कैसे/कब, kya/kaise/kab, काय/कसे) never map, so a truly
  unanswerable Hindi question (canteen menu, leave) gains no domain
  terms and still refuses.
- English queries are unchanged (no mapped token -> identical text),
  apart from spelling variants (molding->moulding, color->colour).
- Roman keys avoid English homographs (band/par/mat/kal are NOT
  mapped) so English text is never silently reinterpreted.
"""
from .ollama_client import tokenize

# (english SOP terms, [Hindi/Marathi Devanagari + Hinglish variants])
_GROUPS = [
    # --- core FPA / quality vocabulary ---
    ("gauge", ["गेज", "मापक", "मापयंत्र", "gej", "gage", "mapak"]),
    ("calibration", ["कैलिब्रेशन", "अंशांकन", "अंशशोधन", "anshankan",
                     "kelibration"]),
    ("torque", ["टॉर्क", "कसाव", "tork", "kasav"]),
    ("checkpoint", ["चेकपॉइंट", "चेकपॉईंट", "जांचबिंदु", "तपासणीबिंदु",
                    "chekpoint"]),
    ("inspection check", ["जांच", "तपासणी", "तपास", "निरीक्षण",
                          "jaanch", "janch", "tapasani", "tapas",
                          "nirikshan"]),
    # चेक is the loanword "check" only: expanding it to
    # inspection/verify too matched unrelated SOPs and hurt ranking.
    ("check", ["चेक", "chek"]),
    ("inspector", ["निरीक्षक", "इंस्पेक्टर", "तपासनीस", "nirikshak"]),
    ("defect", ["दोष", "डिफेक्ट", "खराबी", "त्रुटी", "dosh",
                "kharabi", "truti", "defekt"]),
    ("machine", ["मशीन", "मशिन", "यंत्र", "mashin", "yantra"]),
    ("part component", ["पार्ट", "पुर्जा", "घटक", "purja", "ghatak"]),
    ("revision", ["रिवीजन", "रिव्हिजन", "संशोधन", "आवृत्ती",
                  "sanshodhan", "aavrutti"]),
    ("approval approve", ["स्वीकृति", "मंजुरी", "मंजूरी", "अनुमोदन",
                          "manjuri", "manzuri", "swikriti",
                          "anumodan", "apruval"]),
    ("rejection reject", ["अस्वीकृति", "रिजेक्शन", "नकार", "nakar",
                          "rejeksan", "aswikriti"]),
    ("batch", ["बैच", "तुकडी"]),
    ("lot", ["लॉट"]),
    ("supplier", ["आपूर्तिकर्ता", "सप्लायर", "पुरवठादार",
                  "aapoortikarta", "puravthadar", "supalayar"]),
    ("material", ["सामग्री", "मटेरियल", "माल", "साहित्य", "samagri",
                  "maal", "sahitya", "meterial"]),
    ("raw material", ["कच्चा", "कच्चामाल", "kachcha"]),
    ("temperature", ["तापमान", "टेंपरेचर", "tapman"]),
    ("pressure", ["दबाव", "प्रेशर", "दाब", "dabav", "daab",
                  "preshar"]),
    ("moulding mould", ["मोल्डिंग", "मोल्ड", "ढलाई", "साचा",
                        "molding", "mold", "sacha", "dhalai"]),
    ("cavity", ["कैविटी", "कॅविटी", "गुहा", "guha"]),
    ("flash", ["फ्लैश", "फ्लॅश"]),
    ("sink mark", ["सिंक"]),
    ("mark", ["मार्क"]),
    ("quality", ["गुणवत्ता", "दर्जा", "गुणवत्तेचा", "gunvatta"]),
    ("standard", ["मानक", "स्टैंडर्ड", "manak"]),
    ("sop procedure", ["एसओपी", "कार्यपद्धती", "प्रक्रिया", "prakriya",
                       "karyapaddhati"]),
    ("process", ["प्रोसेस", "प्रक्रिया"]),
    ("setting", ["सेटिंग"]),
    ("parameter", ["पैरामीटर", "मापदंड", "mapdand"]),
    ("limit", ["सीमा", "मर्यादा", "लिमिट", "seema", "maryada"]),
    ("tolerance", ["टॉलरेंस", "सहिष्णुता", "sahishnuta"]),
    ("dimension", ["आयाम", "परिमाण", "aayam", "pariman"]),
    ("measurement measure", ["मापन", "माप", "mapan", "maap"]),
    ("weight", ["वजन", "वज़न", "vajan"]),
    ("length", ["लंबाई", "लांबी", "lambai", "lambi"]),
    ("width", ["चौड़ाई", "रुंदी", "chaudai", "rundi"]),
    ("thickness", ["मोटाई", "जाडी", "motai", "jadi"]),
    ("diameter", ["व्यास", "vyas"]),
    ("hole", ["छेद", "होल", "भोक", "chhed", "bhok"]),
    ("surface", ["सतह", "पृष्ठभाग", "satah", "prushthabhag"]),
    ("finish", ["फिनिश"]),
    ("colour color", ["रंग", "कलर", "rang"]),
    ("colour", ["color"]),
    ("color", ["colour"]),
    ("shade", ["शेड", "छटा", "chhata"]),
    ("gloss", ["चमक", "ग्लॉस", "chamak"]),
    ("matte", ["मैट"]),
    ("scratch", ["खरोंच", "स्क्रॅच", "kharoch"]),
    ("crack", ["दरार", "क्रैक", "तडा", "daraar", "tada"]),
    ("bubble", ["बुलबुला", "बबल", "bulbula"]),
    ("burn", ["बर्न", "जलन", "jalan"]),
    ("short shot", ["शॉर्टशॉट"]),
    ("short", ["शॉर्ट"]),
    ("shot", ["शॉट"]),
    ("warpage", ["टेढ़ापन", "वार्पेज", "वाकडेपणा", "tedhapan"]),
    ("shrinkage", ["सिकुड़न", "श्रिंकेज", "sikudan"]),
    ("cooling", ["कूलिंग", "ठंडक", "thandak"]),
    ("heating heater", ["हीटिंग", "हीटर"]),
    ("barrel", ["बैरल"]),
    ("nozzle", ["नोजल", "नॉझल"]),
    ("screw", ["स्क्रू", "पेच", "pech"]),
    ("clamp", ["क्लैंप", "क्लॅम्प"]),
    ("force", ["बल", "फोर्स", "bal"]),
    ("injection", ["इंजेक्शन"]),
    ("holding", ["होल्डिंग"]),
    ("cushion", ["कुशन"]),
    ("cycle", ["साइकिल", "चक्र", "chakra"]),
    ("time", ["समय", "वेळ", "टाइम", "samay"]),
    ("speed", ["गति", "स्पीड", "वेग", "gati"]),
    ("vent", ["वेंट"]),
    ("runner", ["रनर"]),
    ("sprue", ["स्प्रू"]),
    ("gate", ["गेट"]),
    ("ejector", ["इजेक्टर"]),
    ("pin", ["पिन"]),
    ("core", ["कोर"]),
    ("insert", ["इंसर्ट"]),
    ("resin", ["रेजिन", "रेझिन"]),
    ("plastic", ["प्लास्टिक"]),
    ("granules", ["दाना", "ग्रॅन्युल", "daana"]),
    ("masterbatch", ["मास्टरबैच"]),
    ("drying dryer", ["ड्राइंग", "ड्रायर", "सुखाना", "sukhana"]),
    ("moisture", ["नमी", "ओलावा", "मॉइश्चर", "nami", "olava"]),
    ("contamination", ["संदूषण", "sandushan"]),
    ("spot", ["धब्बा", "डाग", "dhabba", "daag"]),
    ("streak", ["स्ट्रीक"]),
    ("flow", ["फ्लो", "प्रवाह", "pravah"]),
    ("weld", ["वेल्ड"]),
    ("line", ["लाइन", "रेषा", "resha"]),
    ("parting line", ["पार्टिंग"]),
    # --- FPA system / QMS vocabulary ---
    ("fpa first piece approval", ["एफपीए"]),
    ("piece", ["पीस"]),
    ("golden sample", ["गोल्डन"]),
    ("sample", ["सैंपल", "नमूना", "नमुना", "namuna"]),
    ("quarantine", ["क्वारंटाइन", "क्वारंटाईन"]),
    ("hold", ["होल्ड"]),
    ("segregation segregate", ["अलगाव", "वेगळे", "alagav"]),
    ("containment", ["कंटेनमेंट"]),
    ("ncr", ["एनसीआर"]),
    ("scar", ["स्कार"]),
    ("capa corrective action", ["कापा"]),
    ("root cause", ["मूलकारण"]),
    ("root", ["मूल", "mul"]),
    ("cause", ["कारण", "karan"]),
    ("corrective", ["सुधारात्मक", "सुधार", "sudhar"]),
    ("preventive", ["प्रतिबंधात्मक", "रोकथाम", "roktham"]),
    ("action", ["कारवाई", "कार्रवाई", "कृती", "karwai", "kruti"]),
    ("audit", ["ऑडिट", "लेखापरीक्षण"]),
    ("training", ["प्रशिक्षण", "ट्रेनिंग", "prashikshan"]),
    ("operator", ["ऑपरेटर", "चालक", "chalak"]),
    ("engineer", ["इंजीनियर", "अभियंता", "abhiyanta"]),
    ("manager", ["मैनेजर", "व्यवस्थापक", "vyavasthapak"]),
    ("shift", ["शिफ्ट", "पाली", "pali"]),
    ("production", ["उत्पादन", "प्रोडक्शन", "utpadan"]),
    ("dispatch", ["डिस्पैच", "रवाना", "पाठवणी", "rawana"]),
    ("packing", ["पैकिंग", "पॅकिंग"]),
    ("label", ["लेबल"]),
    ("barcode", ["बारकोड"]),
    ("bin", ["बिन"]),
    ("store", ["स्टोर", "भंडार", "गोदाम", "bhandar", "godam"]),
    ("grn goods receipt", ["जीआरएन"]),
    ("invoice", ["इनवॉइस", "चालान", "chalan"]),
    ("quantity", ["मात्रा", "matra"]),
    ("iqc incoming inspection", ["आयक्यूसी"]),
    ("receiving receipt", ["प्राप्ति", "रिसीविंग", "prapti"]),
    ("certificate", ["प्रमाणपत्र", "सर्टिफिकेट", "pramanpatra"]),
    ("report", ["रिपोर्ट", "अहवाल", "ahwal"]),
    ("record", ["रिकॉर्ड", "नोंद", "nond"]),
    ("document", ["दस्तावेज", "दस्तऐवज", "dastavej"]),
    ("drawing", ["ड्रॉइंग", "रेखाचित्र", "rekhachitra"]),
    ("specification", ["विनिर्देश", "स्पेसिफिकेशन", "स्पेक",
                       "vinirdesh"]),
    ("requirement", ["आवश्यकता", "गरज", "aavashyakta", "garaj"]),
    ("criteria", ["मानदंड", "निकष", "nikash"]),
    ("valid validity", ["वैध", "मान्य", "वैधता", "vaidh", "manya"]),
    ("expiry expire", ["समाप्ति", "मुदत", "एक्सपायरी", "samapti",
                       "mudat"]),
    ("date", ["तारीख", "दिनांक", "tarikh", "dinank"]),
    ("maintenance", ["मेंटेनेंस", "रखरखाव", "देखभाल", "rakhrakhav",
                     "dekhbhal"]),
    ("breakdown", ["ब्रेकडाउन", "बिघाड", "bighad"]),
    ("repair", ["मरम्मत", "दुरुस्ती", "marammat", "durusti"]),
    ("changeover", ["चेंजओवर"]),
    ("setup", ["सेटअप"]),
    ("trial", ["ट्रायल", "चाचणी", "chachani"]),
    ("patrol", ["पॅट्रोल", "पेट्रोल", "गस्त"]),
    ("release", ["रिलीज", "रिलीझ"]),
    ("rework", ["रीवर्क", "पुनर्काम", "punarkam"]),
    ("scrap", ["स्क्रैप", "भंगार", "bhangar"]),
    ("sorting sort", ["सॉर्टिंग", "छंटाई", "निवड", "chhantai",
                      "nivad"]),
    ("suspect", ["संदिग्ध", "संशयित", "sandigdh"]),
    ("traceability", ["ट्रेसेबिलिटी"]),
    ("assembly", ["असेंबली", "जोडणी", "jodni"]),
    ("firewall", ["फायरवॉल"]),
    ("paint", ["पेंट", "रंगकाम"]),
    ("coating", ["कोटिंग"]),
    ("wrench", ["रिंच", "पाना", "paana"]),
    ("bolt", ["बोल्ट"]),
    ("nut", ["नट"]),
    ("washer", ["वॉशर"]),
    ("thread", ["थ्रेड", "चूड़ी", "chudi"]),
    ("tight", ["टाइट", "कसलेले"]),
    ("loose", ["ढीला", "सैल", "dheela", "sail"]),
    ("vibration", ["कंपन", "kampan"]),
    ("noise", ["शोर", "shor"]),
    # गळती (MR leakage); Roman "galti" is NOT mapped — in Hinglish
    # it means "mistake", not leakage.
    ("leakage leak", ["लीकेज", "गळती"]),
    ("oil", ["तेल", "ऑयल", "tel"]),
    ("grease", ["ग्रीस"]),
    ("water", ["पानी", "पाणी", "paani"]),
    ("air", ["hawa"]),
    ("escalate", ["एस्केलेट"]),
    ("bin card", ["बिनकार्ड"]),
    ("ok", ["ओके"]),
    ("ng", ["एनजी"]),
    ("pass", ["पास"]),
    ("fail", ["फेल", "नापास", "napas"]),
    ("point", ["बिंदु", "बिंदू", "bindu"]),
    ("step", ["स्टेप", "स्टेप्स", "पायरी", "पायऱ्या", "payri"]),
    ("current", ["वर्तमान", "सध्याचा", "सध्याच्या", "vartaman"]),
    ("previous", ["पिछला", "पिछले", "मागील", "pichla", "magil"]),
    ("without", ["बिना", "शिवाय", "bina", "shivay"]),
    # Question words (क्या/काय/kya/kaise...) are deliberately NOT
    # mapped: they carry no domain evidence.
]

_TERM_MAP: dict = {}
for _english, _variants in _GROUPS:
    for _variant in _variants:
        # tokenize() normalises Devanagari variants (nukta, candra
        # signs, chandrabindu) the same way it normalises queries,
        # so keys and query tokens always meet in normalised form.
        _tokens = tokenize(_variant)
        if len(_tokens) == 1:
            _TERM_MAP.setdefault(_tokens[0], [])
            for _term in _english.split():
                if _term not in _TERM_MAP[_tokens[0]]:
                    _TERM_MAP[_tokens[0]].append(_term)

# Marathi/Hindi inflection: postpositions and verb endings attach to
# the stem (मंजुरीपूर्वी = मंजुरी+पूर्वी, बिंदूवर, तपासायचे, जांचना).
# Strip a known suffix only when the remaining stem is a mapped
# domain term, so unrelated words are never reinterpreted.
_SUFFIXES = (
    "आल्यावर", "झाल्यावर", "आल्यास", "पूर्वी", "नंतर", "साठी",
    "मध्ये", "मधून", "कडे", "वरून", "पर्यंत", "पासून", "कडून",
    "ायचे", "ायचा", "ायची", "ायला", "ावे", "ावी", "ावा",
    "तून", "वर", "ला", "ने", "नी", "चा", "ची", "चे", "च्या",
    "ों", "ना", "नी", "ने", "ता", "ती", "ते", "कर", "ात", "त",
    "ाला", "ाने", "ाचा", "ाची", "ाचे", "ा", "ी", "े", "ो",
)
_MAX_ADDED_TERMS = 60


def _lookup(token: str):
    if token in _TERM_MAP:
        return _TERM_MAP[token]
    for suffix in _SUFFIXES:
        if token.endswith(suffix) and len(token) > len(suffix):
            stem = token[:-len(suffix)]
            # Single-char suffix stripping needs a longer stem so
            # e.g. माला (garland) never becomes माल (material).
            if len(suffix) == 1 and len(stem) < 4:
                continue
            if stem in _TERM_MAP:
                return _TERM_MAP[stem]
    return None


def expansion_terms(text: str) -> list:
    """English SOP terms a HI/Hinglish/MR query expands to (deduped,
    order-stable, capped). Empty for plain English / unanswerable
    non-domain questions."""
    added, seen = [], set()
    present = set(tokenize(text))
    for token in tokenize(text):
        for term in _lookup(token) or ():
            if term not in seen and term not in present:
                seen.add(term)
                added.append(term)
                if len(added) >= _MAX_ADDED_TERMS:
                    return added
    return added


def expand_query(text: str) -> str:
    """Original query + appended English domain terms.

    Retrieval-only: the prompt, audit hash and citations always use
    the user's original wording. Unchanged text when nothing maps.
    """
    added = expansion_terms(text)
    if not added:
        return text or ""
    return f"{text} {' '.join(added)}"


# ---- answer-language detection (explicit param always wins) ------
_MR_MARKERS = {"आहे", "आहेत", "काय", "आणि", "नाही", "साठी",
               "कसा", "कशी", "कसे", "जुळवायचा", "तपासणीत", "धरले",
               "जाते", "करा", "तयार", "लॉटसाठी", "कधी", "स्थिती",
               "मध्ये", "तपासणी", "तपासायचे", "करायचे", "कोणत्या",
               "कोणता", "सध्याच्या", "आल्यावर", "पायऱ्या", "मंजुरी",
               "कसे", "कधी", "कुठे", "किती", "झाले", "करावे",
               "तपासावे", "नमुना", "दस्तऐवज", "अहवाल", "कारण",
               "किती"}
_HI_MARKERS = {"है", "हैं", "क्या", "और", "नहीं", "चाहिए", "करना",
               "कैसे", "कहाँ", "कब", "कितना", "कितने", "स्वीकृति",
               "करनी", "करें", "बताओ", "होगा", "वाला", "वाली",
               "पहले", "बाद", "आए", "मिले", "कौन", "कारण"}
_HINGLISH_MARKERS = {"kya", "kaise", "chahiye", "karna", "karni",
                     "hai", "hain", "nahi", "kab", "kahan", "kitna",
                     "kitne", "kiti", "kitī", "karan", "kāraṇ",
                     "kaaran", "kaun", "aur", "pehle", "baad",
                     "batao", "karo", "karein", "hoga", "wala",
                     "wali", "mein", "par", "se", "ka", "ki", "ke",
                     "ko", "bhi", "toh", "abhi", "wala"}


def detect_language(text: str):
    """'hi' | 'mr' | 'hinglish' | None (English/unknown).

    Devanagari script alone cannot separate Hindi from Marathi, so
    marker words decide; ties default to Hindi. Roman text needs
    >=2 Hinglish markers (one 'hai'/'par' proves nothing)."""
    # Roman transliteration diacritics (kitī, kāraṇ) split tokens
    # in tokenize(); fold them so markers match either spelling.
    import unicodedata
    folded = "".join(
        ch for ch in unicodedata.normalize("NFKD", text or "")
        if not unicodedata.combining(ch))
    tokens = tokenize(folded)
    if not tokens:
        return None
    if any("ऀ" <= ch <= "ॿ" for tok in tokens for ch in tok):
        mr = sum(tok in _MR_MARKERS or tok.endswith("साठी")
                 or tok.endswith("मध्ये") for tok in tokens)
        hi = sum(tok in _HI_MARKERS for tok in tokens)
        return "mr" if mr > hi else "hi"
    hits = sum(tok in _HINGLISH_MARKERS for tok in tokens)
    return "hinglish" if hits >= 2 else None
