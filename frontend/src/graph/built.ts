import type { GraphResponse } from '../api/schemas'
import { buildGraph, createSymbolIndex, type BuiltGraph, type SymbolRef } from './model'

export interface GraphModel extends BuiltGraph {
  /** Graph node id for an `/ask` source, or null when it cannot be matched. */
  resolveSymbol: (ref: SymbolRef) => string | null
}

const cache = new WeakMap<GraphResponse, GraphModel>()

/**
 * One graph model per fetched payload, shared by the canvas and the chat panel. Sharing also means a canvas
 * that remounts (route change and back) starts from the layout it had already computed.
 */
export function getGraphModel(data: GraphResponse, owner: string, repo: string): GraphModel {
  let model = cache.get(data)
  if (!model) {
    const built = buildGraph(data, owner, repo)
    model = { ...built, resolveSymbol: createSymbolIndex(built.graph) }
    cache.set(data, model)
  }
  return model
}
