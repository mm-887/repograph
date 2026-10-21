import os
import math
from app import config
from fastapi import HTTPException
from app.graph.registry import get_graph
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from app.github.repo_ref import InvalidRepoError, checkout_path, parse_repo_url, validate_repo_id
from app.github.repo_lock import RepoBusy, repo_operation
from app.github.sync import clone_repo, CloneFailed, RepoAlreadyExists, SuspiciousCheckout
from pydantic import BaseModel
from app.parser.pipeline import index_repo
from app.graph import manifest
from app.graph.vector_store import search
from app.rag.engine import answer_question
import networkx as nx
from fastapi.middleware.cors import CORSMiddleware

class RepoUrl(BaseModel):
    repo_url: str
class Query(BaseModel):
    question: str

app = FastAPI(title="RepoGraph", version="0.1.0")


origins = [
    "http://localhost:5173",
    "http://localhost:5174", 
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,          
    allow_credentials=True,
    allow_methods=["*"],          
    allow_headers=["*"],           
)

@app.get("/")
async def root():
    return {"message": "Hello World", "status": "running", "app": "RepoGraph"}
@app.exception_handler(InvalidRepoError)
async def invalid_repo_handler(request: Request, exc: InvalidRepoError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})

@app.exception_handler(RepoBusy)
async def repo_busy_handler(request: Request, exc: RepoBusy):
    return JSONResponse(
        status_code=409,
        content={"detail": f"{exc.ref.owner}/{exc.ref.repo} is already being cloned or indexed; wait for it to finish and try again."},
    )

@app.post("/repos/clone")
def clone_repo_endpoint(repo: RepoUrl):
    ref = parse_repo_url(repo.repo_url)
    with repo_operation(ref):
        try:
            full_path, owner, repo_name = clone_repo(repo.repo_url)
        except RepoAlreadyExists as e:
            full_path, owner, repo_name = e.path, e.ref.owner, e.ref.repo
        except SuspiciousCheckout as e:
            raise HTTPException(
                status_code=409,
                detail=f"{e.ref.owner}/{e.ref.repo} exists in repository storage but is not a valid git checkout; remove it manually and retry.",
            )
        except CloneFailed as e:
            raise HTTPException(status_code=500, detail=str(e))
        except InvalidRepoError:
            raise
        except Exception:
            raise HTTPException(status_code=500, detail="Clone failed")

        graph = index_repo(owner, repo_name)
    return {
        "message": "Repo cloned successfully", 
        "full_path": full_path, 
        "owner": owner, 
        "repo_name": repo_name,
        "graph": {
            "nodes": graph.G.number_of_nodes(),
            "edges": graph.G.number_of_edges()
        }
    }
@app.get("/repos/{owner}/{repo_name}/query")
async def query_endpoint(owner: str, repo_name: str, function_name: str):
    validate_repo_id(owner, repo_name)
    graph = get_graph(owner, repo_name)
    if not graph:
        raise HTTPException(status_code=404, detail="Repo not found")
    node_id = graph.resolve_node(function_name)
    if not node_id:
        raise HTTPException(status_code=404, detail="Function not found")
    callers= [graph.G.nodes[nid].get('name', nid) for nid in graph.get_callers(node_id)]
    callees = [graph.G.nodes[nid].get('name', nid) for nid in graph.get_callees(node_id)]
    return {
            "function": function_name,
            "callers": callers,
            "callees": callees,
            "node_id": node_id,
        }
    
@app.post("/repos/{owner}/{repo_name}/index")
def index_repo_endpoint(owner: str, repo_name: str):
    ref = validate_repo_id(owner, repo_name)
    with repo_operation(ref):
        path = checkout_path(ref)
        if not os.path.exists(path):
            raise HTTPException(status_code=404, detail="Repo not found")
        graph = index_repo(owner, repo_name)
    return {
        "message": "Repo indexed successfully",
        "owner": owner,
        "repo_name": repo_name,
        "graph": {
            "nodes": graph.G.number_of_nodes(),
            "edges": graph.G.number_of_edges()
        }
    }

@app.get("/repos/{owner}/{repo_name}/search")
def search_endpoint(owner: str, repo_name: str, query: str):
    validate_repo_id(owner, repo_name)
    results = search(owner, repo_name, query)
    if not results:
        raise HTTPException(status_code=404, detail="No results found")
    return results
    
@app.post("/repos/{owner}/{repo_name}/ask")
def ask_endpoint(owner: str, repo_name: str, query: Query):
    validate_repo_id(owner, repo_name)
    result = answer_question(owner, repo_name, query.question)
    if not result:
        raise HTTPException(status_code=404, detail="Could not answer question")
    if isinstance(result, str):
        return {"answer": result}
    return result

@app.get("/repos/{owner}/{repo_name}/debug")
def debug_endpoint(owner: str, repo_name: str, question: str = ""):
    from app.rag.engine import resolve_seed_node
    validate_repo_id(owner, repo_name)
    graph = get_graph(owner, repo_name)
    if not graph:
        return {"error": "Graph not loaded. Re-index first."}
    
    call_edges = [(u, v) for u, v, d in graph.G.edges(data=True) if d.get('type') == 'calls']
    sample_edges = [
        {"from": graph.G.nodes[u].get('name', u), "to": graph.G.nodes[v].get('name', v)}
        for u, v in call_edges[:20]
    ]
    
    result = {
        "nodes": graph.G.number_of_nodes(),
        "edges": graph.G.number_of_edges(),
        "call_edges": len(call_edges),
        "sample_call_edges": sample_edges,
        "name_index_size": len(graph.name_index),
        "sample_names": list(graph.name_index.keys())[:20],
        "index": manifest.index_status(owner, repo_name, graph),
    }
    
    if question:
        vector_res = search(owner, repo_name, question, n_results=5)
        seed = resolve_seed_node(graph, question, vector_res)
        seed_name = graph.G.nodes[seed].get('name') if seed else None
        reverse_keywords = ("who calls", "what calls", "where is", "called by", "callers", "uses of", "depend on", "impact")
        is_reverse = any(kw in question.lower() for kw in reverse_keywords)
        traversal_dir = "in" if is_reverse else "out"
        bfs_result = graph.bfs(seed, max_depth=4, max_nodes=15, direction=traversal_dir) if seed else []
        bfs_names = [graph.G.nodes[n].get('name', n) for n in bfs_result] if bfs_result else []
        result["seed_node_id"] = seed
        result["seed_node_name"] = seed_name
        result["bfs_path"] = bfs_names
        result["traversal_direction"] = traversal_dir
    
    return result

def _spiral_positions(G):
    """Cheap O(n) stand-in for spring_layout: nodes on a sunflower spiral in the unit disk, in insertion order
    (so nodes parsed from the same file stay close). Meant only as a seed for a client-side layout."""
    n = max(G.number_of_nodes(), 1)
    golden_angle = math.pi * (3 - math.sqrt(5))
    return {
        node: (math.sqrt((i + 0.5) / n) * math.cos(i * golden_angle), math.sqrt((i + 0.5) / n) * math.sin(i * golden_angle))
        for i, node in enumerate(G.nodes)
    }

@app.get("/repos/{owner}/{repo_name}/graph")
def get_graph_visual(owner: str, repo_name: str, layout: bool = True):
    validate_repo_id(owner, repo_name)
    graph = get_graph(owner, repo_name)
    if not graph:
        raise HTTPException(status_code=404, detail="Repo not found. Please clone it first.")

    # layout=false skips the expensive spring_layout (minutes on large graphs) for clients that lay the graph out themselves.
    pos = nx.spring_layout(graph.G, k=0.5, iterations=50) if layout else _spiral_positions(graph.G)

    nodes = []
    for node_id, attrs in graph.G.nodes(data=True):
        node_type = attrs.get('type', 'module') 
        if 'class' in str(attrs.get('name', '')).lower(): node_type = 'class'
        nodes.append({
            "id": str(node_id),
            "data": { 
                "label": attrs.get('name', str(node_id)),
                "type": node_type 
            },
            "position": { "x": pos[node_id][0] * 1000, "y": pos[node_id][1] * 1000 }
        })
    edges = []
    for u, v, attrs in graph.G.edges(data=True):
        edges.append({
            "id": f"e{u}-{v}",
            "source": str(u),
            "target": str(v),
            "type": attrs.get('type'),
            "animated": attrs.get('type') == 'calls',
            "style": { "stroke": "#2dd4bf" if attrs.get('type') == 'calls' else "#3f3f46" }
        })
        
    return {
        "nodes": nodes,
        "edges": edges
    }
