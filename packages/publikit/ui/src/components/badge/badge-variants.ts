import { cva } from 'class-variance-authority';

export const badgeVariants = cva(
  'inline-flex items-center justify-center gap-0.5 whitespace-nowrap rounded-full font-medium leading-none shrink-0',
  {
    variants: {
      variant: {
        default: 'bg-primary text-primary-foreground',
        count: 'bg-badge text-badge-foreground tabular-nums',
        status: 'bg-secondary text-secondary-foreground',
        destructive: 'bg-destructive text-destructive-foreground',
        outline: 'bg-transparent border border-border text-foreground',
      },
      size: {
        xs: 'min-h-3 min-w-3 px-1 text-[9px]',
        sm: 'min-h-4 min-w-4 px-1.5 text-[10px]',
        md: 'min-h-5 min-w-5 px-2 text-xs',
        lg: 'min-h-6 min-w-6 px-2.5 text-sm',
      },
      position: {
        'top-end': 'absolute -top-1.5 -end-2.5',
        'top-start': 'absolute -top-1.5 -start-2.5',
        'bottom-end': 'absolute -bottom-1.5 -end-2.5',
        'bottom-start': 'absolute -bottom-1.5 -start-2.5',
        inline: '',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'sm',
      position: 'inline',
    },
  }
);

export const badgeContentVariants = cva('inline-flex items-center gap-0.5 leading-none [&>svg]:shrink-0', {
  variants: {
    size: {
      xs: 'text-[9px]',
      sm: 'text-[10px]',
      md: 'text-xs',
      lg: 'text-sm',
    },
  },
  defaultVariants: {
    size: 'sm',
  },
});
