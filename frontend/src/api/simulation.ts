import { authFetch, readJson } from './authFetch'
import { parseSimulation, simulationRequest, type SavingsSimulationInput, type SavingsSimulationResult } from '../data/savingsSimulation'
import { parseHeldComparison, type HeldComparison, type heldRequest } from '../data/heldComparison'

export async function simulateSavings(input: SavingsSimulationInput, signal?: AbortSignal): Promise<SavingsSimulationResult> {
  const response = await authFetch('/api/simulation/savings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(simulationRequest(input)),
    signal,
  })
  return parseSimulation(await readJson(response, '시뮬레이션 계산에 실패했습니다.'))
}

export async function compareHeldSavings(body: ReturnType<typeof heldRequest>, signal?: AbortSignal): Promise<HeldComparison> {
  const response = await authFetch('/api/simulation/held-comparison', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  return parseHeldComparison(await readJson(response, '가입 상품 비교 계산에 실패했습니다.'))
}
