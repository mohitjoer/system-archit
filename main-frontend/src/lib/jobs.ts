import { backendFetch } from '@/lib/backend';

export const PAGE_SIZE = 12;

const SORTS = {
  newest: { createdAt: -1 },
  oldest: { createdAt: 1 },
  budget_high: { budget: -1 },
  budget_low: { budget: 1 },
  deadline: { deadline: 1 },
} as const;

export type SortKey = keyof typeof SORTS;

export interface OpenJob {
  _id: string;
  jobId: string;
  title: string;
  description: string;
  category: string;
  budget: number;
  budgetType: 'fixed' | 'hourly';
  budgetMax: number | null;
  deadline: string;
  createdAt: string;
  proposalCount: number;
  client: { clientId: string; name: string; image: string };
}

export interface OpenJobQuery {
  search?: string | null;
  category?: string | null;
  min?: string | null;
  max?: string | null;
  budgetType?: string | null;
  sort?: string | null;
  page?: string | null;
}

export interface OpenJobResult {
  data: OpenJob[];
  total: number;
  page: number;
  pageSize: number;
  pageCount: number;
}

/**
 * Single source of truth for browsing open jobs. Used by the /jobs/open server
 * component and mirrored by GET /api/jobs/open — do not duplicate the query.
 */
export async function queryOpenJobs(params: OpenJobQuery = {}): Promise<OpenJobResult> {
  const qs = new URLSearchParams();

  const search = params.search?.trim();
  if (search) qs.set('search', search);

  const category = params.category?.trim();
  if (category && category !== 'all') qs.set('category', category);

  const min = params.min?.trim();
  if (min) qs.set('min', min);

  const max = params.max?.trim();
  if (max) qs.set('max', max);

  const budgetType = params.budgetType?.trim();
  if (budgetType === 'fixed' || budgetType === 'hourly') qs.set('budgetType', budgetType);

  const sort = params.sort?.trim();
  if (sort) qs.set('sort', sort);

  const page = params.page?.trim();
  if (page) qs.set('page', page);

  try {
    const res = await backendFetch(`/api/jobs/open?${qs.toString()}`);
    if (!res.ok) {
      return { data: [], total: 0, page: 1, pageSize: PAGE_SIZE, pageCount: 1 };
    }
    const result = (await res.json()) as OpenJobResult;
    return {
      data: result.data ?? [],
      total: result.total ?? 0,
      page: result.page ?? 1,
      pageSize: result.pageSize ?? PAGE_SIZE,
      pageCount: result.pageCount ?? 1,
    };
  } catch {
    return { data: [], total: 0, page: 1, pageSize: PAGE_SIZE, pageCount: 1 };
  }
}
