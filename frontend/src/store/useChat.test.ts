import { beforeEach, describe, expect, it } from 'vitest'
import type { AskResult } from '../api'
import useChatStore from './useChat'

const store = () => useChatStore.getState()
const result: AskResult = { answer: 'a', seedSymbol: null, direction: null, traversedPath: [], sources: [], noContext: false }

describe('useChat store', () => {
  beforeEach(() => useChatStore.setState({ threads: {}, pending: {} }))

  it('keeps a separate conversation per repository', () => {
    store().addUser('psf/requests', 'who calls send?')
    store().addBot('psf/requests', 'who calls send?', result)
    store().addUser('fastapi/fastapi', 'hello')
    expect(store().threads['psf/requests'].map((m) => m.role)).toEqual(['user', 'bot'])
    expect(store().threads['fastapi/fastapi'].map((m) => m.role)).toEqual(['user'])
  })

  it('gives every message a unique id and lets errors be removed for a retry', () => {
    store().addUser('a/b', 'q')
    store().addError('a/b', 'q', 'boom')
    const [user, error] = store().threads['a/b']
    expect(user.id).not.toBe(error.id)
    store().removeMessage('a/b', error.id)
    expect(store().threads['a/b']).toEqual([user])
  })

  it('tracks in-flight questions per repository', () => {
    store().setPending('a/b', true)
    expect(store().pending['a/b']).toBe(true)
    expect(store().pending['c/d']).toBeUndefined()
    store().setPending('a/b', false)
    expect(store().pending['a/b']).toBe(false)
  })
})
