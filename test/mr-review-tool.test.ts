import { describe, expect, it, vi } from 'vitest'
import type { Config } from '../src/config.ts'
import { registerMrReviewTool } from '../src/mr-review-tool.ts'

/**
 * mr_review_six 的接线回归。
 *
 * 针对一次真实故障：工具把**运行名**（`mr-review-<类别>`）当作子代理调用的 provider 参数，
 * 而该参数是 **provider 名**（`SubagentRuntime` 按它查表），真实环境因此一律
 * `no subagent provider registered for "mr-review-security"` 失败。
 * 此前没有任何测试覆盖该调用，所以编译通过与其余单测全绿都发现不了。
 *
 * DSH 子代理 `startActivation(spec)` 入参有两代形状：
 * - 0.2.1-rc.x / 0.2.2-rc.1：请求体在 `request` 下（provider / label / request / signal / delivery）；
 * - 0.2.2-rc.2 起（含 0.3.0-rc.2）：prompt / parent / agentOptions 拍平到 spec 顶层，
 *   SubagentService 同时开始提供 `rootOf()`。实现据此分支，测试两代都要覆盖。
 */

interface Call {
  provider: string
  label: string
  request: Record<string, unknown> | undefined
  prompt: unknown
  parent: unknown
  agentOptions: unknown
  signal: unknown
  delivery: string
}

/** 采集 subagents.startActivation 入参的工具 harness，返回立刻完成的假 activation。 */
function harness(options: { modern?: boolean } = {}) {
  const calls: Call[] = []
  const register = vi.fn()
  const ctx = {
    subagents: {
      ...(options.modern ? { rootOf: () => undefined } : {}),
      startActivation: async (spec: Record<string, any>) => {
        calls.push({
          provider: spec.provider,
          label: spec.label,
          request: spec.request,
          prompt: spec.prompt,
          parent: spec.parent,
          agentOptions: spec.agentOptions,
          signal: spec.signal,
          delivery: spec.delivery,
        })
        return {
          childId: 'child-1',
          result: Promise.resolve({
            output: [{ type: 'text', text: 'no findings' }],
            stopReason: 'completed',
          }),
          dispose: async () => {},
        }
      },
    },
    tools: { register },
    logger: { info: () => {}, warn: () => {} },
  } as any
  return { ctx, calls, register }
}

/** 注册工具并执行一次单类别审查，返回捕获到的 startActivation 调用。 */
async function runOnce(config: Config, categories = ['security'], modern = false): Promise<Call[]> {
  const { ctx, calls, register } = harness({ modern })
  registerMrReviewTool(ctx, config)
  const tool = register.mock.calls[0]?.[0]
  expect(tool, 'mr_review_six 未注册').toBeTruthy()
  const parent = { options: { provider: 'deepseek-official', model: 'deepseek-v4-flash' } }
  await tool.execute(
    { repoDir: '/repo', baseSha: 'a'.repeat(40), headSha: 'b'.repeat(40), categories },
    { agent: parent, signal: new AbortController().signal },
  )
  return calls
}

describe('mr_review_six 的 subagent provider 接线', () => {
  it('第一个参数是 provider 名（缺省 fork），不是运行名', async () => {
    const calls = await runOnce({})
    expect(calls).toHaveLength(1)
    expect(calls[0].provider).toBe('fork')
    // 关键回归：绝不能把运行标签当 provider 名
    expect(calls[0].provider).not.toMatch(/^mr-review-/)
  })

  it('config.subagentProvider 可覆盖 provider 名', async () => {
    const calls = await runOnce({ subagentProvider: 'spawn' })
    expect(calls[0].provider).toBe('spawn')
  })

  it('每个类别各起一个子代理，仍共用同一 provider 名', async () => {
    const calls = await runOnce({}, ['security', 'bug'])
    expect(calls).toHaveLength(2)
    expect(calls.map(call => call.provider)).toEqual(['fork', 'fork'])
  })

  it('旧版（无 rootOf）：请求体在 request 下，signal 与 label 走 spec 顶层', async () => {
    const calls = await runOnce({})
    expect(calls[0].request?.parent).toBeTruthy()
    expect(calls[0].request?.prompt).toBeTruthy()
    // 0.2.1-rc.1：request 的类型是 Omit<SubagentStartRequest, 'label' | 'signal'>，
    // 这两项若塞进 request 会被类型拒绝（运行时也可能被忽略）。
    expect(calls[0].request?.signal).toBeUndefined()
    expect(calls[0].request?.label).toBeUndefined()
    expect(calls[0].signal).toBeInstanceOf(AbortSignal)
    expect(calls[0].label).toBe('mr-review:security')
    // 只把结果返回给调用方，不额外通知模型
    expect(calls[0].delivery).toBe('caller')
  })

  it('0.3.0（有 rootOf）：prompt/parent/agentOptions 拍平到 spec 顶层，不再包 request', async () => {
    const calls = await runOnce({}, ['security'], true)
    expect(calls).toHaveLength(1)
    expect(calls[0].request).toBeUndefined()
    expect(calls[0].prompt).toBeTruthy()
    expect(calls[0].parent).toBeTruthy()
    expect(calls[0].signal).toBeInstanceOf(AbortSignal)
    expect(calls[0].label).toBe('mr-review:security')
    expect(calls[0].delivery).toBe('caller')
  })
})
