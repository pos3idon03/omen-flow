import { BaseEdge, Position, type EdgeProps } from '@xyflow/react';
import type { Point, WayBack } from '../../utils/proposal';

const STUB = 18;
const CORNER = 12;

/** Through all points from top to bottom, without corners. One that leaves at the side goes round its own step first. */
function pathThrough([first, ...others]: Point[], fromSide: boolean): string {
  const rest = fromSide ? [{ x: first.x + STUB, y: first.y + 24 }, ...others] : others;
  let at = first;
  const bends = rest.map((to, index) => {
    const middle = (at.y + to.y) / 2;
    const out = fromSide && index === 0 ? `${to.x},${at.y}` : `${at.x},${middle}`;
    at = to;
    return `C ${out} ${to.x},${middle} ${to.x},${to.y}`;
  });
  return `M ${first.x},${first.y} ${bends.join(' ')}`;
}

/** Straight from point to point, with round corners. */
function pathRound(points: Point[]): string {
  const towards = (from: Point, to: Point) => {
    const length = Math.hypot(to.x - from.x, to.y - from.y) || 1;
    const part = Math.min(CORNER, length / 2) / length;
    return `${from.x + (to.x - from.x) * part},${from.y + (to.y - from.y) * part}`;
  };
  const corners = points.slice(1, -1).map((corner, index) =>
    `L ${towards(corner, points[index])} Q ${corner.x},${corner.y} ${towards(corner, points[index + 2])}`);
  const end = points[points.length - 1];
  return `M ${points[0].x},${points[0].y} ${corners.join(' ')} L ${end.x},${end.y}`;
}

/** From the right side of a step round the others to the right side of an earlier one. */
function pointsBack(from: Point, to: Point, { lane, out, into }: WayBack): Point[] {
  const leaves = out === undefined ? [{ x: lane, y: from.y }]
    : [{ x: from.x + STUB, y: from.y }, { x: from.x + STUB, y: out }, { x: lane, y: out }];
  const comes = into === undefined ? [{ x: lane, y: to.y }]
    : [{ x: lane, y: into }, { x: to.x + STUB, y: into }, { x: to.x + STUB, y: to.y }];
  return [from, ...leaves, ...comes, to];
}

/** An arrow on the way that the layout has kept free for it. */
export default function RoutedEdge({
  sourceX, sourceY, sourcePosition, targetX, targetY, data, label, labelStyle, labelBgStyle, labelBgPadding,
  labelBgBorderRadius, style, markerEnd,
}: EdgeProps) {
  const way = data as { points?: Point[]; label?: Point; back?: WayBack };
  const from = { x: sourceX, y: sourceY };
  const to = { x: targetX, y: targetY };
  const path = way.back
    ? pathRound(pointsBack(from, to, way.back))
    : pathThrough([from, ...(way.points ?? []), to], sourcePosition === Position.Right);
  const at = way.back ? { x: way.back.lane, y: (sourceY + targetY) / 2 } : way.label;
  return (
    <BaseEdge
      path={path}
      labelX={at?.x}
      labelY={at?.y}
      {...{ label, labelStyle, labelBgStyle, labelBgPadding, labelBgBorderRadius, style, markerEnd }}
    />
  );
}
