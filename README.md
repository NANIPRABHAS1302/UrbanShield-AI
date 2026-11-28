# UrbanShield AI — Smart City Safety Platform

[![Status](https://img.shields.io/badge/Status-Hackathon--Ready-brightgreen.svg)](#)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](#)
[![Framework](https://img.shields.io/badge/Framework-FastAPI-009688.svg)](#)
[![Library](https://img.shields.io/badge/Library-NetworkX-orange.svg)](#)
[![UI/UX](https://img.shields.io/badge/UI/UX-MNC--Grade-cyan.svg)](#)

UrbanShield AI is a predictive safety intelligence platform for urban mobility. It coordinates computer vision anomaly metrics, graph neural networks (GNN), and multi-agent reinforcement learning (MARL) simulations to compute real-time safe transit routes, monitor smart city hazard grids, and safeguard citizens.

---

## 🌟 Core Features

* **Multi-Model AI Safety Pipeline**: Coordinated inference across CNN CCTV telemetry, GNN pathfinding, and MARL mitigation agents.
* **MNC-Grade UI/UX**: Premium dark/light themes, localStorage persistence, live system clocks, and active geo-location syncing.
* **Interactive Leaflet.js Overlay Map**: Visualizes Safe/Danger zones, congestion paths (colored by traffic levels), and Emergency Coverage areas (dashed help point ranges).
* **Women Safety Shield Mode**: Restructures GNN edge weights to penalize poorly-lit routes and prioritize areas with emergency dispatch points.
* **Guardian Control Hub**: Real-time companion tracking, route deviation alerts, timeline logs, and interactive Emergency Contact register management (CRUD).
* **Emergency SOS Dispatch**: Speech-to-text simulation triggers full-screen warning overlays and SMS dispatch broadcasts.
* **Citizen incident reporting**: Log local events to update the community risk heatmap dynamically.

---

## 📂 Project Structure

```text
UrbanShield-AI/
  ├── backend/               # FastAPI Backend Core
  │   ├── app.py             # REST API Entry Point & CORS Setup
  │   ├── safety_engine.py   # Pipeline Orchestrator
  │   ├── data_store.py      # Flat JSON Storage Controller
  │   ├── ai_modules/        # GNN, CNN, MARL, and Classifier modules
  │   └── utils.py           # Shared Math & Normalization Helpers
  ├── data/                  # Seeding Configurations & Active JSON Stores
  ├── frontend/              # MNC-Grade Client Assets
  │   ├── index.html         # Operation Shell
  │   ├── script.js          # Interactive Leaflet map & API client bindings
  │   ├── style.css          # Glassmorphic responsive styling rules
  │   └── pages/             # Route Analysis, Guardian, SOS, Trends dashboards
  ├── ARCHITECTURE.md        # System Topology & Data Flow Docs
  ├── feature_matrix.md      # Comparison vs Traditional Mapping Apps
  ├── demo_script.md         # End-to-End Presentation Checklist
  └── requirements.txt       # Python Dependencies
```

---

## 🚀 Quick Start

### 1. Prerequisite Checklist
Make sure you have **Python 3.10+** and **Git** installed on your system.

### 2. Run the Installation
Initialize a virtual environment, install dependencies, and launch the development server:

```bash
# Clone the repository
git clone https://github.com/your-username/UrbanShield-AI.git
cd UrbanShield-AI

# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows use: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Start the FastAPI Uvicorn server
python -m backend.app
```

### 3. Open the Application
* **Web Client**: Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser.
* **Swagger API Docs**: Open [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

---

## 📘 Documentation Links

For advanced reviews, check out our dedicated repository documentation:
1. **[ARCHITECTURE.md](file:///c:/UrbanShield-AI/ARCHITECTURE.md)**: Explains the detailed topological layouts, sequence flows, and REST endpoints.
2. **[feature_matrix.md](file:///c:/UrbanShield-AI/feature_matrix.md)**: Details the competitive analysis and parameters of UrbanShield AI vs Google/Apple Maps.
3. **[demo_script.md](file:///c:/UrbanShield-AI/demo_script.md)**: Provides a step-by-step pitch script for live demonstrations.

---

## 🛡️ Hackathon Scope

This MVP project keeps the AI modules lightweight, clean, and highly explainable. While GNN pathweighting uses real NetworkX path routing, the CNN and MARL components are simulated with structured inputs to demonstrate production telemetry without complex cloud overhead, making the codebase perfectly clean, robust, and presentation-ready.

---

<!-- ARCHITECTURE:START -->
## System Architecture

<p align="center">
  <img src="docs/architecture.svg" width="100%" alt="Advanced System Architecture" />
</p>

<details>
<summary><strong>Developer Deep-Dive: Data Contracts &amp; Mermaid Spec</strong></summary>

```mermaid
flowchart LR
  subgraph client["Client & Ingestion"]
    leaflet_map["Leaflet.js Interactive Map<br/>[React · Leaflet.js]<br/>Origin / Dest + GPS"]
  end
  subgraph api["Orchestration & API"]
    fastapi_gw["FastAPI Gateway (REST /route)<br/>[FastAPI · JWT · SQLite]<br/>REST /route · Auth"]
  end
  subgraph compute["Spatial & Routing Engine"]
    spatial_risk[("Bengaluru Spatial Data & Risk Scorer<br/>[MCDA · SQLAlchemy]<br/>Crime · Light · Crowd · POI")]
    nx_router{"NetworkX Weighted Safe-Routing<br/>[NetworkX · Dijkstra]<br/>Safest · Balanced · Fast"}
  end
  subgraph output["Explainability & Output"]
    safe_geojson[("GeoJSON Safe Path & Risk Breakdown<br/>[GeoJSON · MCDA Scores]<br/>15/15 Automated Tests")]
    crimson_alert["High-Risk Crimson Alert Branch<br/>[Geofence · Deviation]<br/>Danger Zone Trigger"]
  end
  leaflet_map -->|"REST/JSON"| fastapi_gw
  fastapi_gw -->|"Query Bounds"| spatial_risk
  spatial_risk -->|"Risk Weights"| nx_router
  nx_router -->|"GeoJSON"| safe_geojson
  nx_router -.->|"High Risk"| crimson_alert
  classDef data fill:#3B1F06,stroke:#F59E0B,color:#F8FAFC;
  classDef process fill:#13203A,stroke:#38BDF8,color:#F8FAFC;
  classDef decision fill:#1E1B4B,stroke:#818CF8,color:#F8FAFC;
  classDef error fill:#3F0A0A,stroke:#FF2A2A,color:#F8FAFC;
  classDef output fill:#042F2E,stroke:#10B981,color:#F8FAFC;
  classDef start fill:#064E3B,stroke:#10B981,color:#F8FAFC;
  class leaflet_map start;
  class fastapi_gw process;
  class spatial_risk data;
  class nx_router decision;
  class safe_geojson output;
  class crimson_alert error;
```

| Layer | Component | Input → Output | Failure / Fallback |
| :--- | :--- | :--- | :--- |
| Client & Ingestion | **Leaflet.js Interactive Map** (`React · Leaflet.js`) | User coords & safety prefs → REST /route payload | Falls back to cached Bengaluru bounds if GPS denied |
| Orchestration & API | **FastAPI Gateway (REST /route)** (`FastAPI · JWT · SQLite`) | HTTP JSON request → Authenticated routing job | Returns 422 schema validation error or cached corridor |
| Spatial & Routing Engine | **Bengaluru Spatial Data & Risk Scorer** (`MCDA · SQLAlchemy`) | Road edges + incident DB → Composite risk weights | Defaults missing telemetry layers to baseline corridor priors |
| Spatial & Routing Engine | **NetworkX Weighted Safe-Routing** (`NetworkX · Dijkstra`) | Weighted graph → 3 ranked polyline routes | Falls back to fastest path if risk-constrained path is disconnected |
| Explainability & Output | **GeoJSON Safe Path & Risk Breakdown** (`GeoJSON · MCDA Scores`) | Ranked paths → GeoJSON FeatureCollection | Gracefully omits optional POI markers on partial query |
| Explainability & Output | **High-Risk Crimson Alert Branch** (`Geofence · Deviation`) | Live GPS / risk threshold → Crimson safety alert | Queues offline alert banner + nearest emergency helpline |

</details>
<!-- ARCHITECTURE:END -->
