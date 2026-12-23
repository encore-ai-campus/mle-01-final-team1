import { authFetch, readJson } from './authFetch'
import { parseSimulation, simulationRequest, type SavingsSimulationInput, type SavingsSimulationResult } from '../data/savingsSimulation'

export async function simulateSavings(input: SavingsSimulationInput, signal?: AbortSignal): Promise<SavingsSimulationResult> {
  const response = await authFetch('/api/simulation/savings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(simulationRequest(input)),
    signal,
  })
  return parseSimulation(await readJson(response, '시뮬레이션 계산에 실패했습니다.'))
}
