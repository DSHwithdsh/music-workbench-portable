import { NavidromePanel, PanelHost } from './src/main/ets/Navidrome';

@Builder
function navidromeView(host: PanelHost) {
  NavidromePanel({ host: host })
}

export function panel(): WrappedBuilder<[PanelHost]> {
  return wrapBuilder(navidromeView);
}
