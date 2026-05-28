import json
from typing import TypedDict, List
from langchain_ollama import OllamaLLM
from langgraph.graph import StateGraph, START, END

# 1. State Configuration Tracking Graph Parameters
class AgentState(TypedDict):
    risks: dict
    anti_patterns: List[str]
    features: List[dict]
    critical_modules: List[dict]  # Populated by Extractor Node
    recommendations: List[dict]   # Final Output populated by Analyst Node


# 🟢 NODE 1: Extractor Node (Filters down structural graph data)
def extractor_node(state: AgentState) -> dict:
    """
    Ranks the top 5 most critical architectural vulnerabilities and safely
    extracts structural centrality metrics without losing key mappings.
    """
    risks = state["risks"]
    # List of dictionaries ko reference lookup map mein badla
    feature_map = {f["module"]: f for f in state["features"]}
    
    # Highest risk modules ko pehle process karne ke liye sorting
    sorted_modules = sorted(risks.items(), key=lambda x: x[1], reverse=True)[:5]
    critical_modules = []
    
    for module, score in sorted_modules:
        mod_feat = feature_map.get(module, {})
        
        # 🛠️ BULLETPROOF EXTRACTION: Dono flat object aur nested 'features' structure ko support karta hai
        in_deg = mod_feat.get("in_degree", mod_feat.get("features", {}).get("in_degree", 0))
        out_deg = mod_feat.get("out_degree", mod_feat.get("features", {}).get("out_degree", 0))
        cycles = mod_feat.get("cycle_count", mod_feat.get("features", {}).get("cycle_count", 0))
        fiedler = mod_feat.get("fiedler_value", mod_feat.get("features", {}).get("fiedler_value", 0.0))
        laplacian_cent = mod_feat.get("laplacian_centrality", mod_feat.get("features", {}).get("laplacian_centrality", 0.0))
        
        critical_modules.append({
            "module": module,
            "score": score,
            "in_degree": int(in_deg),
            "out_degree": int(out_deg),
            "cycle_count": int(cycles),
            "fiedler_value": float(fiedler),
            "laplacian_centrality": float(laplacian_cent)
        })
        
    return {"critical_modules": critical_modules}


# 🔵 NODE 2: Analyst Node (Runs local LLM reasoning over RTX 3050 GPU)
def analyst_node(state: AgentState) -> dict:
    """
    Feeds extracted features to a local Ollama agent to generate 
    highly contextual codebase refactoring strategies.
    """
    llm = OllamaLLM(model="qwen2.5-coder:3b",base_url="http://127.0.0.1:11434", temperature=0.2)
    anti_patterns = state["anti_patterns"]
    recommendations = []
    
    for mod in state["critical_modules"]:
        # 🧪 Debug trace print lagaya hai taaki uvicorn terminal par asli matrix dikhe
        print(f"📡 [LangGraph Node Debug] Processing Matrix -> Node: {mod['module']} | In-Degree: {mod['in_degree']} | Out-Degree: {mod['out_degree']} | Laplacian: {mod['laplacian_centrality']}")
        
        # Update ONLY the prompt inside your analyst_node loop:
        prompt = f"""
        You are an advanced software architecture expert specializing in Spectral Graph Theory and Network Topology.
        Analyze this Python component for structural vulnerabilities:
        - Module Name: {mod['module']}
        - Defect Prediction Risk: {mod['score']:.2f}
        - Fan-In Centrality (In-Degree): {mod['in_degree']}
        - Fan-Out Centrality (Out-Degree): {mod['out_degree']}
        - Circular Dependency Cycles Impacted: {mod['cycle_count']}
        - Graph Algebraic Connectivity (Fiedler Value): {mod['fiedler_value']:.4f}
        - Graph Laplacian Energy Centrality: {mod['laplacian_centrality']:.4f}
        - Active Codebase Anti-Patterns: {", ".join(anti_patterns) if anti_patterns else "None"}

        CRITICAL SPECTRAL GRAPH THEORY RULES FOR ANALYSIS:
        1. The 'Graph Laplacian Energy Centrality' quantifies failure propagation. If this score is HIGH (e.g., > 50.0), a bug in this module will cause a catastrophic cascading failure across the entire system matrix. Warn the user about 'High Spectral Energy Ripple Risk'.
        2. The 'Fiedler Value' (Algebraic Connectivity) measures global network robustness. A lower Fiedler value means the entire codebase structure is tightly bound and fragile to architectural changes.
        3. If Out-Degree is 0, this is strictly a LEAF node data-extractor/helper. It is NOT an orchestrator.
        4. If Out-Degree > 0, this is a HUB or ORCHESTRATOR.
        5. Your explanation MUST explicitly mention the structural impact of the Laplacian Energy or Fiedler Value score provided.

        Return your output strictly as a valid JSON object matching this schema:
        {{
            "severity": "critical/high/medium/low",
            "explanation": "Write a unique 2-sentence architectural analysis mapping the specific module risk to its Graph Laplacian matrix energy and dependency boundaries.",
            "actions": [
                "Technical code refactoring action item specific to this module's outbound topology",
                "Decoupling or architectural boundary action item based on spectral energy minimization"
            ]
        }}
        """
        try:
            response = llm.invoke(prompt).strip()
            
            # Clean up potential LLM markdown code blocks if the model appends them
            if response.startswith("```json"):
                response = response.split("```json")[1].split("```")[0].strip()
            elif response.startswith("```"):
                response = response.split("```")[1].split("```")[0].strip()
                
            ai_insights = json.loads(response)
            
            recommendations.append({
                "module": mod["module"],
                "severity": ai_insights.get("severity", "medium"),
                "explanation": ai_insights.get("explanation", ""),
                "actions": ai_insights.get("actions", [])
            })
        except Exception as e:
            print(f"⚠️ Ollama logic fallback triggered for {mod['module']}: {e}")
            # Safe runtime fallback if JSON validation cracks
            severity = "critical" if mod["score"] >= 0.8 else "high" if mod["score"] >= 0.6 else "medium"
            recommendations.append({
                "module": mod["module"],
                "severity": severity,
                "explanation": f"Module `{mod['module']}` handles system orchestration and exhibits structural risk profile.",
                "actions": [
                    "Isolate outbound coupling footprints cleanly using interface wrappers.",
                    "Review dependency topology paths manually via the network visualization canvas."
                ]
            })
            
    return {"recommendations": recommendations}


# 🕸️ 3. Compile the LangGraph State Engine Workflow Pipeline
def run_langgraph_reasoning(risks: dict[str, float], anti_patterns: list[str], features: list[dict]) -> list[dict]:
    """
    Executes the multi-node LangGraph system state tracking graph.
    """
    # Initialize state chart graph builder
    workflow = StateGraph(AgentState)
    
    # Assign processing structures as nodes
    workflow.add_node("extractor", extractor_node)
    workflow.add_node("analyst", analyst_node)
    
    # Establish pipeline flow edges
    workflow.add_edge(START, "extractor")
    workflow.add_edge("extractor", "analyst")
    workflow.add_edge("analyst", END)
    
    # Compile graph to run
    app = workflow.compile()
    
    # Inject inputs into structural state
    initial_state: AgentState = {
        "risks": risks,
        "anti_patterns": anti_patterns,
        "features": features,
        "critical_modules": [],
        "recommendations": []
    }
    
    final_output = app.invoke(initial_state)
    return final_output["recommendations"]