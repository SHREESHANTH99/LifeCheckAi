import { SkeletonBase } from "../ui/SkeletonBase";

export function DashboardSkeleton() {
  return (
    <div className="min-h-screen" role="status" aria-label="Loading conditions">
      <div className="sticky top-16 z-30 border-b border-border-default bg-bg-primary/90 px-4 py-3 sm:px-8">
        <div className="mx-auto flex max-w-7xl items-center gap-3">
          <SkeletonBase className="h-12 flex-1 rounded-xl" />
          <SkeletonBase className="h-12 w-12 shrink-0 rounded-xl" />
        </div>
      </div>

      <div className="mx-auto flex max-w-7xl flex-col gap-6 px-4 py-6 sm:px-8 sm:py-8">
        <div className="space-y-3 rounded-card border border-border-default bg-bg-card p-6">
          <SkeletonBase className="h-8 w-44 rounded-lg" />
          <SkeletonBase className="h-4 w-72 rounded" />
          <SkeletonBase className="h-4 w-full max-w-xl rounded" />
        </div>

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="space-y-4 rounded-card border border-border-default bg-bg-card p-5">
              <SkeletonBase className="h-3.5 w-24 rounded" />
              <SkeletonBase className="h-9 w-20 rounded-lg" />
              <SkeletonBase className="h-3 w-full rounded" />
            </div>
          ))}
        </div>

        <div className="space-y-3 rounded-card border border-border-default bg-bg-card p-6">
          <SkeletonBase className="h-5 w-36 rounded" />
          <SkeletonBase className="h-10 w-full rounded-xl" />
          <SkeletonBase className="h-40 w-full rounded-xl" />
        </div>
      </div>
    </div>
  );
}
