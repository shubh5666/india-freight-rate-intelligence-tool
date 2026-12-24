import * as React from 'react';
import { cva, type VariantProps } from 'class-variance-authority';
import { clsx } from 'clsx';
import { twMerge } from 'tailwind-merge';
// shadcn/ui Button pattern: locally owned, accessible native button + CVA variants.
const variants = cva('inline-flex items-center justify-center gap-2 rounded-lg text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-600 disabled:opacity-50 disabled:pointer-events-none px-4 py-2.5', {
  variants:{variant:{default:'bg-emerald-800 text-white hover:bg-emerald-900',outline:'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50',ghost:'text-slate-600 hover:bg-slate-100'}},defaultVariants:{variant:'default'},
});
export function Button({className,variant,...props}:React.ButtonHTMLAttributes<HTMLButtonElement> & VariantProps<typeof variants>) {
  return <button className={twMerge(clsx(variants({variant}),className))} {...props}/>;
}
