"""Cache-augmented: the whole CV in the system prompt, kept by the prompt cache."""

from app.services.knowledge.cag.knowledge import MODE, CagKnowledge, render_corpus

__all__ = ["MODE", "CagKnowledge", "render_corpus"]
