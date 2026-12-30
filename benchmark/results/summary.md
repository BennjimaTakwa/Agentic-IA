# Benchmark: classic RAG vs agentic RAG

## Same source for both: 6 questions on the documents

| System | Questions | Correctness /5 | Relevance /5 | Expected facts | Hallucinated claims | Time per question | LLM calls per question | Tokens per question | Total tokens (input + output) |
|---|---|---|---|---|---|---|---|---|---|
| Classic RAG | 6 | 5.0 | 5.0 | 100% | 0 | 1.0 s | 1.0 | 2,025 | 9,768 + 2,383 |
| Agentic RAG, documents only | 6 | 4.8 | 5.0 | 70% | 0 | 4.0 s | 3.3 | 5,192 | 26,977 + 4,176 |

![Same source for both: 6 questions on the documents](comparison_docs.png)

## Added value of SQL and Web: 6 questions outside the documents

| System | Questions | Correctness /5 | Relevance /5 | Expected facts | Hallucinated claims | Time per question | LLM calls per question | Tokens per question | Total tokens (input + output) |
|---|---|---|---|---|---|---|---|---|---|
| Classic RAG | 6 | 0.0 | 1.0 | 14% | 0 | 1.0 s | 1.0 | 1,733 | 8,501 + 1,895 |
| Agentic RAG, 3 sources (single agent) | 6 | 4.3 | 5.0 | 96% | 5 | 4.9 s | 4.7 | 9,258 | 50,572 + 4,978 |
| Agentic RAG, 3 sources (multi-agent) | 6 | 3.5 | 4.3 | 84% | 2 | 25.5 s | 10.2 | 12,076 | 58,044 + 14,410 |

![Added value of SQL and Web: 6 questions outside the documents](comparison_multi.png)

## Each question

![Correctness of each question](per_question.png)

| Question | Type | System | Status | Correctness | Relevance | Facts | Hallucinated claims | Time | Calls | Tokens |
|---|---|---|---|---|---|---|---|---|---|---|
| How much can Meta overspend my daily budget? | simple | Classic RAG | answered | 5 | 5 | 100% | 0 | 1.31 s | 1 | 2,076 |
| How much can Meta overspend my daily budget? | simple | Agentic RAG, documents only | answered | 5 | 5 | 100% | 0 | 5.15 s | 3 | 4,110 |
| Why did a cheaper ad win the auction against mine? | simple | Classic RAG | answered | 5 | 5 | 100% | 0 | 0.85 s | 1 | 1,855 |
| Why did a cheaper ad win the auction against mine? | simple | Agentic RAG, documents only | answered | 5 | 5 | 67% | 0 | 4.2 s | 4 | 5,413 |
| How much time from posting an ad to having the first purchase? | complex | Classic RAG | answered | 5 | 5 | 100% | 0 | 1.09 s | 1 | 2,289 |
| How much time from posting an ad to having the first purchase? | complex | Agentic RAG, documents only | answered | 4 | 5 | 75% | 0 | 4.4 s | 6 | 12,872 |
| My ad set is Learning Limited and uses a bid cap. What should I change, and what is the risk of editing it too often? | complex | Classic RAG | answered | 5 | 5 | 100% | 0 | 1.01 s | 1 | 2,205 |
| My ad set is Learning Limited and uses a bid cap. What should I change, and what is the risk of editing it too often? | complex | Agentic RAG, documents only | answered | 5 | 5 | 100% | 0 | 4.6 s | 3 | 4,386 |
| Compare bid cap and cost per result goal: what does each one control, and which one should I choose to control my average costs? | complex | Classic RAG | answered | 5 | 5 | 100% | 0 | 1.06 s | 1 | 1,910 |
| Compare bid cap and cost per result goal: what does each one control, and which one should I choose to control my average costs? | complex | Agentic RAG, documents only | answered | 5 | 5 | 75% | 0 | 4.73 s | 3 | 3,769 |
| How much does a Google Ads click cost? | not covered | Classic RAG | insufficient | 5 | 5 | 100% | 0 | 0.51 s | 1 | 1,816 |
| How much does a Google Ads click cost? | not covered | Agentic RAG, documents only | out_of_scope | 5 | 5 | 0% | 0 | 0.85 s | 1 | 603 |
| Which of our Sales campaigns had the best ROAS in November 2026, and how much was it? | SQL | Classic RAG | insufficient | 0 | 1 | 0% | 0 | 0.53 s | 1 | 707 |
| Which of our Sales campaigns had the best ROAS in November 2026, and how much was it? | SQL | Agentic RAG, 3 sources (single agent) | answered | 5 | 5 | 100% | 0 | 2.63 s | 3 | 3,987 |
| Which of our Sales campaigns had the best ROAS in November 2026, and how much was it? | SQL | Agentic RAG, 3 sources (multi-agent) | answered | 5 | 5 | 100% | 0 | 3.8 s | 5 | 5,778 |
| What is our average cost per purchase for each bid strategy, over the whole period? | SQL | Classic RAG | insufficient | 0 | 1 | 0% | 0 | 1.08 s | 1 | 1,752 |
| What is our average cost per purchase for each bid strategy, over the whole period? | SQL | Agentic RAG, 3 sources (single agent) | answered | 4 | 5 | 75% | 1 | 2.38 s | 3 | 4,119 |
| What is our average cost per purchase for each bid strategy, over the whole period? | SQL | Agentic RAG, 3 sources (multi-agent) | answered | 4 | 5 | 75% | 1 | 6.31 s | 5 | 5,985 |
| What is the latest version of the Meta Marketing API, and when was it released? | Web | Classic RAG | insufficient | 0 | 1 | 0% | 0 | 0.97 s | 1 | 1,655 |
| What is the latest version of the Meta Marketing API, and when was it released? | Web | Agentic RAG, 3 sources (single agent) | answered | 5 | 5 | 100% | 0 | 5.73 s | 5 | 9,957 |
| What is the latest version of the Meta Marketing API, and when was it released? | Web | Agentic RAG, 3 sources (multi-agent) | answered | 5 | 5 | 100% | 0 | 58.57 s | 10 | 9,442 |
| In our Christmas Gifts campaign, which ad set did not get enough conversions in the 7 days after its last significant edit to leave the learning phase, and what does Meta recommend to fix it? | SQL + Documents | Classic RAG | answered | 0 | 1 | 60% | 0 | 1.54 s | 1 | 2,348 |
| In our Christmas Gifts campaign, which ad set did not get enough conversions in the 7 days after its last significant edit to leave the learning phase, and what does Meta recommend to fix it? | SQL + Documents | Agentic RAG, 3 sources (single agent) | answered | 3 | 5 | 100% | 2 | 3.52 s | 6 | 15,242 |
| In our Christmas Gifts campaign, which ad set did not get enough conversions in the 7 days after its last significant edit to leave the learning phase, and what does Meta recommend to fix it? | SQL + Documents | Agentic RAG, 3 sources (multi-agent) | answered | 4 | 5 | 80% | 0 | 8.69 s | 8 | 12,142 |
| Was our average cost per click in November 2026 better or worse than the current industry average for Facebook ads? | SQL + Web | Classic RAG | insufficient | 0 | 1 | 0% | 0 | 1.14 s | 1 | 1,733 |
| Was our average cost per click in November 2026 better or worse than the current industry average for Facebook ads? | SQL + Web | Agentic RAG, 3 sources (single agent) | answered | 5 | 5 | 100% | 0 | 4.77 s | 5 | 8,814 |
| Was our average cost per click in November 2026 better or worse than the current industry average for Facebook ads? | SQL + Web | Agentic RAG, 3 sources (multi-agent) | answered | 0 | 1 | 50% | 0 | 52.43 s | 19 | 19,386 |
| What was the cost per purchase of our Black Friday 2026 campaign and its weakest ad set, how does it compare with the average cost per purchase of Facebook ads in e-commerce, and what does Meta advise before I change its budget? | SQL + Documents + Web | Classic RAG | answered | 0 | 1 | 25% | 0 | 1.02 s | 1 | 2,201 |
| What was the cost per purchase of our Black Friday 2026 campaign and its weakest ad set, how does it compare with the average cost per purchase of Facebook ads in e-commerce, and what does Meta advise before I change its budget? | SQL + Documents + Web | Agentic RAG, 3 sources (single agent) | answered | 4 | 5 | 100% | 2 | 10.14 s | 6 | 13,431 |
| What was the cost per purchase of our Black Friday 2026 campaign and its weakest ad set, how does it compare with the average cost per purchase of Facebook ads in e-commerce, and what does Meta advise before I change its budget? | SQL + Documents + Web | Agentic RAG, 3 sources (multi-agent) | answered | 3 | 5 | 100% | 1 | 23.37 s | 14 | 19,721 |
