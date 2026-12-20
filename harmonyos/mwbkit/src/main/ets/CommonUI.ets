@ComponentV2
export struct Action {
  @Require @Param label: string;
  @Event run: () => void = () => {};
  @Param primary: boolean = false;
  @Param available: boolean = true;

  build() {
    Button(this.label, { type: ButtonType.Normal })
      .fontSize(14).fontWeight(FontWeight.Medium).height(36).borderRadius(10)
      .padding({ left: 15, right: 15 })
      .backgroundColor(this.primary ? $r('app.color.action') : $r('app.color.raised'))
      .fontColor(this.primary ? $r('app.color.on_action') : $r('app.color.ink'))
      .enabled(this.available).onClick(this.run)
  }
}

@ComponentV2
export struct Caption {
  @Require @Param value: string;

  build() {
    Text(this.value).fontSize(13).fontColor($r('app.color.muted')).maxLines(1)
      .textOverflow({ overflow: TextOverflow.Ellipsis })
  }
}

@ComponentV2
export struct Heading {
  @Require @Param title: string;

  build() {
    Text(this.title).fontSize(17).fontWeight(FontWeight.Medium).fontColor($r('app.color.ink'))
  }
}

@ComponentV2
export struct InfoBadge {
  @Require @Param text: string;

  build() {
    Text(this.text).fontSize(12).fontWeight(FontWeight.Medium).fontColor($r('app.color.accent'))
      .backgroundColor($r('app.color.tint')).borderRadius(6)
      .padding({ left: 8, right: 8, top: 4, bottom: 4 }).maxLines(1)
  }
}
