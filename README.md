# AI Analyzer for Slack Channels
### Intelligent Alert Classification & Automated Incident Diagnosis

An AI-powered platform designed to automate the analysis of production alerts generated through Slack channels. The solution combines Machine Learning, Natural Language Processing (NLP), and Multi-Agent AI to classify technical incidents, investigate their root causes, and generate actionable diagnostic reports.

## Overview

Modern software infrastructures generate a large volume of technical alerts, including API errors, network timeouts, authentication failures, scraping errors, and infrastructure issues.

Manually analyzing these notifications is time-consuming and makes it difficult for engineering teams to identify critical incidents and determine their root causes.

**AI Analyzer for Slack Channels** addresses this challenge through an intelligent platform that transforms raw Slack notifications into structured, classified, and contextualized incident reports.

## Key Features

- **Real-Time Alert Ingestion:** Automatically collects technical alerts from Slack channels.
- **Intelligent Alert Classification:** Uses SBERT embeddings and an SVM classifier to categorize incoming alerts.
- **Incident Prioritization:** Helps technical teams identify and organize incidents according to their categories and confidence levels.
- **Root Cause Analysis (RCA):** Investigates selected incidents using historical cases, source code, and external technical resources.
- **Multi-Agent AI System:** Coordinates specialized AI agents to retrieve information, analyze incidents, and generate diagnostic reports.
- **Incident Dashboard:** Provides centralized monitoring, alert tracking, and historical analysis.
- **Human Validation:** Allows engineers to review diagnostic results and enrich the incident knowledge base.

## AI & Machine Learning

The classification pipeline relies on Sentence-BERT (SBERT) for semantic text embeddings and Support Vector Machine (SVM) for supervised classification.

The dataset was constructed from real production alerts and contains **5,956 labeled alerts** distributed across six incident categories.

The classification model achieved a **98.98% weighted F1-score** on the test dataset.

## Technologies

- **Languages:** Python, TypeScript
- **Backend:** NestJS, FastAPI
- **Frontend:** React
- **Machine Learning:** SBERT, SVM, Scikit-learn
- **AI & LLM:** Generative AI, Multi-Agent Systems, RAG
- **Vector Search:** FAISS
- **Messaging:** RabbitMQ, AMQP
- **Databases:** MySQL, MongoDB
- **Infrastructure:** Docker
- **Integrations:** Slack API, Tavily

## Project Objectives

- Reduce manual effort in incident analysis.
- Improve alert classification and organization.
- Accelerate root cause investigation.
- Provide actionable diagnostic recommendations.
- Centralize incident information and historical knowledge.

## Project Context

Developed as part of a Final Year Engineering Project (PFE) in Software Engineering and Software Architecture, in collaboration with WeboBase.

**Academic Year:** 2025–2026

<h2>System Architecture</h2>

<table>
<tr>
<td width="55%" valign="middle">

The following diagram illustrates the overall architecture
of the AI-powered incident analysis platform, from real-time
Slack alert ingestion to intelligent classification and
automated incident diagnosis.

</td>
<td width="45%">
<img src="docs/architecture globale.png" width="100%">
</td>
</tr>
</table>


<h2> Global Multi-Agent Architecture</h2>

<table>
<tr>
<td width="55%" valign="middle">

The global architecture illustrates the interactions between the specialized AI agents and the main components of the platform.

It covers the complete incident analysis workflow, from Slack alert selection and classification to historical case retrieval, source code investigation, web research, context enrichment, and automated Root Cause Analysis (RCA).

The Orchestrator coordinates the agents, while human validation allows engineers to confirm proposed solutions and update the historical knowledge base.

</td>
<td width="45%">
<img src="docs/multiagent.png" width="100%" alt="Global Multi-Agent Architecture">
</td>
</tr>
</table>

<br>

<table>
<tr>
<td width="55%" valign="middle">

### 2. Semantic Similarity Search

The semantic similarity component retrieves historical incidents related to the current alert.

It uses MongoDB to filter historical cases belonging to the same incident category, then BAAI/bge-base-en-v1.5 to generate vector embeddings.

The system combines cosine similarity, exact exception matching, and Jaccard keyword similarity to calculate a final relevance score.

Finally, the Top-K most similar incidents are selected and forwarded to the Orchestrator to enrich the diagnosis with historical knowledge.

</td>
<td width="45%">
<img src="docs/recherche semantque.png" width="100%" alt="Semantic Similarity Search">
</td>
</tr>
</table>

<br>

<table>
<tr>
<td width="55%" valign="middle">

### 3. Intelligent Web Search and Context Retrieval

The web search component retrieves external technical information to support incident investigation.

Using Tavily API, the system collects relevant documents from sources such as Stack Overflow, Reddit, Medium, and GitHub.

The retrieval pipeline combines lexical search (BM25) and semantic search (BGE embeddings) in parallel. Reciprocal Rank Fusion (RRF) merges both rankings, and the 12 most relevant chunks are selected as candidates.

A Cross-Encoder (ms-marco-MiniLM-L-6-v2) then re-ranks these candidates to identify the Top-5 most relevant chunks.

The selected information is formatted and forwarded to the Orchestrator to enrich the LLM context and improve incident diagnosis.

</td>
<td width="45%">
<img src="docs/image.png" width="100%" alt="Intelligent Web Search">
</td>
</tr>
</table>









