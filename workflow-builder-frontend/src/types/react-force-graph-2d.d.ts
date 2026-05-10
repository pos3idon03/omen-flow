declare module 'react-force-graph-2d' {
  import { ComponentType } from 'react';

  interface ForceGraphProps {
    graphData: {
      nodes: { id: string; [key: string]: unknown }[];
      links: { source: string; target: string; [key: string]: unknown }[];
    };
    width?: number;
    height?: number;
    backgroundColor?: string;
    nodeCanvasObject?: (node: any, ctx: CanvasRenderingContext2D, globalScale: number) => void;
    linkCanvasObject?: (link: any, ctx: CanvasRenderingContext2D, globalScale: number) => void;
    nodeRelSize?: number;
    linkDirectionalArrowLength?: number;
    linkDirectionalArrowRelPos?: number;
    cooldownTicks?: number;
    enableZoomInteraction?: boolean;
    enablePanInteraction?: boolean;
    [key: string]: unknown;
  }

  const ForceGraph2D: ComponentType<ForceGraphProps>;
  export default ForceGraph2D;
}
