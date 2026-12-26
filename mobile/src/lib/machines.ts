import { Machine } from './types';
/**
 * Area filter regression guard: backend machine_out has NO area_id field,
 * only area:{id,name}. Filtering on m.area_id alone showed every machine
 * in every area. Inactive machines are not selectable for a new FPA.
 */
export function filterMachinesForArea(list: Machine[], areaId?: string): Machine[] {
  return list.filter((m) => m.is_active !== false &&
    (!areaId || (m.area?.id ?? m.area_id) === areaId));
}
