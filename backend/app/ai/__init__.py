"""Digital FPA AI RAG Gemma3 Copilot (isolated, AI_ENABLED=0 default).

Golden rule: AI retrieves, cites, summarises and drafts — humans
inspect, verify, calculate and approve. Nothing in this package can
approve/reject an inspection, release a hold, close an NCR/SCAR, run
text-to-SQL, do LLM maths, or call any external/cloud service. The
only network peer is loopback Ollama (127.0.0.1:11434).
"""
