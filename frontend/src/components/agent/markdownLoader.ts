import { lazy } from 'react'

// react-markdown + remark are only needed once there is an answer to render: keep them out of the main bundle.
const load = () => import('./MarkdownAnswer')

export const LazyMarkdownAnswer = lazy(load)

/** Start fetching the renderer while the model is still thinking, so the first answer never flashes raw Markdown. */
export const preloadMarkdown = () => void load()
