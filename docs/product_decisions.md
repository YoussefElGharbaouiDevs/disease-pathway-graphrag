# Product decisions — user input, symptoms and safety

Decided by the project author on 21 November 2026. Status: **decided, not yet implemented** (planned for steps 5–6). Frozen test questions for these behaviours: [product questions v1](../evaluation/product_v1/questions.json).

## 1. The user explores a diagnosis, never a symptom

- The explorer starts from a selected **diagnosis**. All [681 scoped diagnoses](../scoped_diseases.md) are selectable.
- A row of about seven **featured diagnoses** is shown as shortcuts. They are chosen by evidence coverage (reviewed paper context), not by prevalence alone, and the row grows as reviewed coverage grows.
- The graph contains diagnoses only; there are no symptom codes.

## 2. Symptom and lay-language input: clarify the topic, never diagnose

When a question describes feelings or symptoms instead of naming a diagnosis, the system helps the user find **a topic to explore**. It never determines **what the user has**.

- **Name translation**: lay wording is matched to a diagnosis the user was already given ("sugar problems" → "Do you mean diabetes? Type 1 or type 2, if your doctor told you?").
- **Body area → topic**: a symptom leads to a choice of body area and then to the related diagnoses that exist in the graph, framed as "conditions involving the stomach", never "you might have".
- **Ask about the doctor**: "Did a doctor give you a diagnosis name? Type it or pick it here."
- **At most two clarifying rounds**, always ending in a list **the user picks from**. The system never states that a diagnosis is likely.
- Clarifications come only from a **small reviewed lookup table** (symptom words and body areas → ICD-10 groups). The language model must not generate candidate diagnoses from its general knowledge.

Rejected: iterative questioning until the model "knows for sure" what the user has. That is a symptom checker (a diagnostic tool), it cannot be certain from text, it would not be backed by the project's sources, and it would require clinical validation.

## 3. Urgent symptoms first

A fixed list of red-flag terms (for example severe or sudden pain, chest pain, bleeding, difficulty breathing, fainting) triggers a **"seek medical care now"** message before any other content, at any point in the conversation.

## 4. Wording of results

- Results describe **population research**: "conditions that came before this diagnosis in registry studies" and "possible contributors discussed in the papers", never "this caused your disease".
- Patient counts are labelled with their real meaning, for example "10,429 patients in the Danish registry had atherosclerosis recorded before COPD", never "people like you".
- Relative risks are study comparisons, not personal probabilities.
- "Nothing found" means nothing was found in the indexed corpus, not evidence against a relationship.

## 5. Disclaimer on every answer

Every answer ends with a notice along these lines: *This tool summarises population research. It is not medical advice and cannot tell you what you have. Discuss these findings with a doctor.* Urgent-symptom input additionally shows the care message first.
