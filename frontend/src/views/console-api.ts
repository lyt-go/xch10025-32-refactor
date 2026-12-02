/** 动作控制台使用的接口聚合，统一从 backend-service 转出。 */
export {
  claimRecyclingCheck,
  closePrepOrder,
  completeRecyclingCheck,
  createPrepOrder,
  listRecyclingChecks as listRecyclingChecksShim,
  lookupPrepMaterials,
  traceRequest,
  updatePrepOrder,
} from '@/api/backend-service'
