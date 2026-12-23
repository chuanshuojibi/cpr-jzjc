import { computed, type Ref } from 'vue'
import { active } from './api'
import type { Account, Job } from './types'

// 最新结果和活动任务独立索引，避免新记录遮住旧的手动任务
export function useJobIndex(jobs: Ref<Job[]>) {
  const index = computed(() => {
    const latest = new Map<string, Job>()
    const queued = new Set<string>()
    const manual = new Set<string>()
    for (const job of jobs.value) {
      if (!latest.has(job.accountId)) latest.set(job.accountId, job)
      if (!active(job)) continue
      queued.add(job.accountId)
      if (job.source === 'manual') manual.add(job.accountId)
    }
    return { latest, queued, manual }
  })
  return {
    jobOf: (a: Account) => index.value.latest.get(a.id),
    manualActive: (a: Account) => index.value.manual.has(a.id),
    inQueue: (a: Account) => index.value.queued.has(a.id),
  }
}
