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



