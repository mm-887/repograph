import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { errorMessage, openRepo, parseGitHubRepoUrl, queryKeys } from '../api'
import useStore from '../store/useStore'

export const repoPath = (owner: string, repo: string) =>
  `/repo/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}`

/**
 * Submit a GitHub URL: opens an indexed repo straight away, otherwise clones it (see openRepo),
 * then routes to the workspace. Progress and errors go to the store so every panel can show them.
 */
export function useOpenRepo() {
  const qc = useQueryClient()
  const navigate = useNavigate()

  return useMutation({
    mutationFn: (input: string) => {
      const store = useStore.getState()
      const ref = parseGitHubRepoUrl(input)
      store.setOpenError(null)
      store.setOpenStatus({
        phase: 'checking',
        target: ref ? `${ref.owner}/${ref.repo}` : input.trim(),
        startedAt: Date.now(),
      })
      return openRepo(input, { onPhase: (phase) => useStore.getState().setOpenPhase(phase) })
    },
    onSuccess: async (r) => {
      // A freshly built graph invalidates anything cached for the repo (layout is re-randomised per build).
      if (r.source !== 'existing') await qc.invalidateQueries({ queryKey: queryKeys.repo(r.owner, r.repo) })
      useStore.getState().addRecentRepo(r.owner, r.repo)
      navigate(repoPath(r.owner, r.repo))
    },
    onError: (e) => useStore.getState().setOpenError(errorMessage(e)),
    onSettled: () => useStore.getState().setOpenStatus(null),
  })
}
