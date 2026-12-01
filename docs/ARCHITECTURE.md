# Architecture overview

JobPilot AI starts as a modular monolith. Government and technology discovery remain separate bounded workflows and share candidate, eligibility, matching, resume, application, deadline and notification services.

External content (web pages, messages, PDFs) is untrusted. Agents must use constrained tools and validated schemas. The LLM must not determine hard eligibility rules alone. Unknown requirements produce `NEEDS_VERIFICATION`.

Application submission, payments, sensitive uploads and legal declarations require explicit human approval.
