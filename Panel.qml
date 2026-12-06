import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

Panel {
  id: root
  moduleName: "io.github.cjdotson12.ytmusic-panel"
  ipcTarget: "ytmusic"
  manageIpc: false

  // -1 is the search field; 0.. are result rows.
  property int cursor: -1
  property bool centredOnBar: false

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color urgent: bar ? bar.urgent : Commons.Color.urgent
  readonly property color accent: Commons.Color.accent
  readonly property color dim: Qt.darker(foreground, 1.55)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  function glyph(cp) { return String.fromCodePoint(cp) }
  readonly property string noteGlyph: glyph(0xF075A)
  readonly property string prevGlyph: glyph(0xF04AE)
  readonly property string nextGlyph: glyph(0xF04AD)
  readonly property string playGlyph: glyph(0xF040A)
  readonly property string volumeGlyph: glyph(Model.volumeGlyphCode(svc.volume, svc.muted))
  readonly property string pauseGlyph: glyph(0xF03E4)

  // While a track plays or is paused, the bar icon is a live sound-wave
  // visualizer in place of the note glyph; idle keeps the glyph.
  readonly property bool showViz: svc.state === "playing"

  property alias service: svc
  Service { id: svc }

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  function inMiddleOfBar() {
    var window = root.QsWindow.window
    if (!window) return false
    var vertical = root.bar && root.bar.vertical
    var at = root.mapToItem(null, root.width / 2, root.height / 2)
    var span = vertical ? window.height : window.width
    var middle = vertical ? at.y : at.x
    return span > 0 && middle > span / 3 && middle < span * 2 / 3
  }

  function openPanel() {
    root.centredOnBar = root.inMiddleOfBar()
    root.open()
    if (root.centredOnBar) Qt.callLater(function() {
      if (root.opened && root.bar) root.bar.setCenterHoverRevealSuppressed(true)
    })
  }

  function togglePanel() {
    if (root.opened) root.close()
    else root.openPanel()
  }

  onOpenedChanged: if (!opened && centredOnBar && bar) {
    bar.setCenterHoverRevealSuppressed(false)
  } else if (opened) {
    cursor = -1
    svc.refresh()
    Qt.callLater(function() { searchInput.forceActiveFocus() })
  }

  readonly property var tabLabels: ["Songs", "Albums", "Playlists"]
  readonly property int tabIndex: Model.TYPES.indexOf(svc.searchType)

  function setTab(index) {
    var type = Model.TYPES[Model.clampIndex(index, Model.TYPES.length)]
    if (type === svc.searchType) return
    svc.setType(type)
    cursor = -1
    // Same query, other kind.
    if (searchInput.text.trim() !== "") svc.search(searchInput.text)
  }

  function runSearch() {
    cursor = -1
    svc.search(searchInput.text)
  }

  function playCursor() {
    if (cursor >= 0 && cursor < svc.results.length) svc.play(svc.results[cursor])
  }

  function enter() {
    if (cursor >= 0) playCursor()
    else if (searchInput.text.trim() !== "") runSearch()
    else svc.toggle()
  }

  function scrollToCursor() {
    if (cursor < 0 || cursor >= resultColumn.children.length) return
    var item = resultColumn.children[cursor]
    Qt.callLater(function() {
      if (!item) return
      var top = item.mapToItem(flick.contentItem, 0, 0).y
      var bottom = top + item.height
      var margin = Style.space(6)
      var maxY = Math.max(0, flick.contentHeight - flick.height)
      if (top < flick.contentY + margin) flick.contentY = Math.max(0, top - margin)
      else if (bottom > flick.contentY + flick.height - margin) flick.contentY = Math.min(maxY, bottom + margin - flick.height)
    })
  }

  IpcHandler {
    target: root.ipcTarget
    function open(): void { root.openPanel() }
    function close(): void { root.close() }
    function toggle(): void { root.togglePanel() }
    function playpause(): void { svc.toggle() }
    function next(): void { svc.next() }
    function prev(): void { svc.prev() }
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.noteGlyph
    // An empty icon suppresses the glyph while the visualizer (below) is drawn.
    iconComponent: root.showViz ? emptyIcon : null
    // Anything but playing shows the note glyph at the same strength as the other bar icons.
    // Wheel over the bar icon changes volume by 5.
    onWheelMoved: function(delta) { svc.changeVolume(delta > 0 ? 5 : -5) }
    Component { id: emptyIcon; Item {} }

    // Sized to the slot on both axes (a vertical bar's slot is as wide as
    // the bar), centred exactly, and columns are dropped when it is narrow.
    Item {
      id: viz
      visible: root.showViz
      readonly property real gap: 1
      readonly property real areaW: Math.max(4, Math.min(button.width - 4, Style.space(26)))
      readonly property real areaH: Math.max(4, Math.min(button.height - 4, Style.bar.iconCanvas > 0 ? Style.bar.iconCanvas : Style.space(16)))
      readonly property int count: Math.max(1, Math.min(12, Math.floor((areaW + gap) / (2 + gap))))
      readonly property real barW: Math.max(1, Math.floor((areaW - (count - 1) * gap) / count))
      readonly property var levels: svc.bars.length > 0 ? Model.resampleBars(svc.bars, count) : []
      x: (button.width - width) / 2
      y: (button.height - height) / 2
      width: count * barW + (count - 1) * gap
      height: areaH
      scale: button.pressScale

      Row {
        anchors.centerIn: parent
        spacing: viz.gap
        Repeater {
          model: viz.count
          Rectangle {
            required property int index
            // Short until the first frame arrives.
            readonly property real level: viz.levels.length > index ? viz.levels[index] : 0
            width: viz.barW
            height: Math.max(2, Math.round(viz.height * (0.12 + 0.88 * level)))
            radius: Math.min(width / 2, 2)
            color: root.accent
            anchors.verticalCenter: parent.verticalCenter
            // No height animation: frames arrive faster than it could finish, so it kept
            // the bar redrawing every vsync. The backend already smooths each band.
            Behavior on color { ColorAnimation { duration: Style.duration(160) } }
          }
        }
      }
    }

    onPressed: function(buttonCode) {
      if (buttonCode === Qt.MiddleButton) svc.toggle()
      else root.togglePanel()
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    centerOnBar: root.centredOnBar
    focusTarget: searchInput
    contentWidth: panel.fittedContentWidth(Style.space(360))
    contentHeight: panel.fittedContentHeight(column.implicitHeight, Style.space(580))

    // Keys the search field does not consume as text. Left unaccepted, typing
    // (including j and k) reaches the field itself.
    Item {
      id: keys
      Keys.onPressed: function(event) {
        var ctrl = event.modifiers & Qt.ControlModifier
        var empty = searchInput.text === ""
        if (event.key === Qt.Key_Escape) { root.close(); event.accepted = true }
        else if (event.key === Qt.Key_Tab || event.key === Qt.Key_Backtab) {
          root.setTab(Model.cycleTab(root.tabIndex, (event.modifiers & Qt.ShiftModifier) || event.key === Qt.Key_Backtab ? -1 : 1))
          event.accepted = true
        }
        else if ((empty || ctrl) && (event.key === Qt.Key_Plus || event.key === Qt.Key_Equal)) { svc.changeVolume(5); event.accepted = true }
        else if ((empty || ctrl) && (event.key === Qt.Key_Minus || event.key === Qt.Key_Underscore)) { svc.changeVolume(-5); event.accepted = true }
        else if (event.key === Qt.Key_Down || (ctrl && event.key === Qt.Key_J)) {
          root.cursor = Model.moveCursor(root.cursor, 1, svc.results.length); root.scrollToCursor(); event.accepted = true
        }
        else if (event.key === Qt.Key_Up || (ctrl && event.key === Qt.Key_K)) {
          root.cursor = Model.moveCursor(root.cursor, -1, svc.results.length); root.scrollToCursor(); event.accepted = true
        }
        else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) { root.enter(); event.accepted = true }
        else if (ctrl && event.key === Qt.Key_Space) { svc.toggle(); event.accepted = true }
        else if (empty && event.key === Qt.Key_Space) { svc.toggle(); event.accepted = true }
        else if (empty && event.key === Qt.Key_Right) { svc.next(); event.accepted = true }
        else if (empty && event.key === Qt.Key_Left) { svc.prev(); event.accepted = true }
        else if (ctrl && event.key === Qt.Key_Right) { svc.next(); event.accepted = true }
        else if (ctrl && event.key === Qt.Key_Left) { svc.prev(); event.accepted = true }
      }
    }

    Flickable {
      id: flick
      anchors.fill: parent
      contentWidth: width
      contentHeight: column.implicitHeight
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      flickableDirection: Flickable.VerticalFlick
      interactive: contentHeight > height

      Column {
        id: column
        x: Style.space(2)
        width: flick.width - Style.space(4)
        spacing: Style.space(12)

        // ---- Now playing -------------------------------------------------
        RowLayout {
          width: parent.width
          spacing: Style.space(12)

          Rectangle {
            id: artBox
            Layout.preferredWidth: Style.space(96)
            Layout.preferredHeight: Style.space(96)
            radius: Style.space(8)
            color: Style.normalFill
            clip: true

            SizedImage {
              anchors.fill: parent
              crop: true
              visible: svc.art !== ""
              url: svc.art !== "" ? "file://" + svc.art : ""
            }
            Text {
              anchors.centerIn: parent
              visible: svc.art === ""
              textFormat: Text.PlainText
              text: root.noteGlyph
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.display
            }
          }

          ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            spacing: Style.space(4)

            Text {
              Layout.fillWidth: true
              textFormat: Text.PlainText
              text: svc.title !== "" ? svc.title : (svc.running ? "Nothing playing" : "Search to start listening")
              color: root.foreground
              font.family: root.fontFamily
              font.pixelSize: Style.font.title
              font.bold: true
              elide: Text.ElideRight
              maximumLineCount: 2
              wrapMode: Text.Wrap
            }
            Text {
              Layout.fillWidth: true
              visible: text !== ""
              textFormat: Text.PlainText
              text: svc.artist
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.body
              elide: Text.ElideRight
            }
            Text {
              Layout.fillWidth: true
              visible: text !== ""
              textFormat: Text.PlainText
              text: Model.queuePosition(svc.queueIndex, svc.queue)
              color: root.accent
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }
            Text {
              Layout.fillWidth: true
              visible: svc.state === "error"
              textFormat: Text.PlainText
              text: svc.statusError
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
              elide: Text.ElideRight
            }
            Text {
              Layout.fillWidth: true
              visible: text !== ""
              textFormat: Text.PlainText
              text: svc.state === "loading" ? "Loading…" : svc.album
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
              elide: Text.ElideRight
            }
          }
        }

        // ---- Progress ----------------------------------------------------
        Column {
          width: parent.width
          spacing: Style.space(4)

          Item {
            id: progressBar
            width: parent.width
            height: Style.space(12)

            Rectangle {
              id: track
              anchors.verticalCenter: parent.verticalCenter
              width: parent.width
              height: Style.space(4)
              radius: height / 2
              color: Style.normalFill
              border.width: 1
              border.color: Style.normalBorderColor

              Rectangle {
                width: parent.width * Model.progress(svc.position, svc.duration)
                height: parent.height
                radius: parent.radius
                color: root.accent
                Behavior on width { NumberAnimation { duration: Style.duration(250); easing.type: Easing.Linear } }
              }
            }
            MouseArea {
              anchors.fill: parent
              enabled: svc.active && svc.duration > 0
              cursorShape: Qt.PointingHandCursor
              onClicked: function(mouse) {
                svc.seek(Model.seekDelta(mouse.x / width, svc.position, svc.duration))
              }
            }
          }

          RowLayout {
            width: parent.width
            Text {
              textFormat: Text.PlainText
              text: Model.formatTime(svc.position)
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
            Item { Layout.fillWidth: true }
            Text {
              textFormat: Text.PlainText
              text: Model.formatTime(svc.duration)
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
          }
        }

        // ---- Transport ---------------------------------------------------
        Row {
          anchors.horizontalCenter: parent.horizontalCenter
          spacing: Style.space(12)

          TransportButton { glyphText: root.prevGlyph; onActivated: svc.prev() }
          TransportButton {
            glyphText: svc.playing ? root.pauseGlyph : root.playGlyph
            big: true
            onActivated: svc.toggle()
          }
          TransportButton { glyphText: root.nextGlyph; onActivated: svc.next() }
        }

        // ---- Volume (mpv's own, independent of the system volume) -------
        RowLayout {
          width: parent.width
          spacing: Style.space(8)

          CursorSurface {
            Layout.preferredWidth: Style.space(28)
            Layout.preferredHeight: Style.space(28)
            foreground: root.foreground
            hasCursor: muteMouse.containsMouse
            radius: Style.cornerRadius
            Text {
              anchors.centerIn: parent
              textFormat: Text.PlainText
              text: root.volumeGlyph
              color: svc.muted ? root.dim : root.foreground
              font.family: root.fontFamily
              font.pixelSize: Style.font.heading
            }
            MouseArea {
              id: muteMouse
              anchors.fill: parent
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: svc.toggleMute()
            }
          }

          PanelSlider {
            id: volumeSlider
            Layout.fillWidth: true
            bar: root.bar
            minimum: 0
            maximum: 100
            step: 5
            integer: true
            value: svc.volume
            opacity: svc.muted ? 0.5 : 1
            onMoved: function(v) { svc.setVolume(v) }
            Binding { target: svc; property: "volumeDragging"; value: volumeSlider.dragging }
          }

          Text {
            Layout.preferredWidth: Style.space(30)
            horizontalAlignment: Text.AlignRight
            textFormat: Text.PlainText
            text: svc.volume + "%"
            color: root.dim
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
          }
        }

        PanelSeparator { foreground: root.foreground }

        // ---- Search ------------------------------------------------------
        BorderSurface {
          width: parent.width
          height: Style.spacing.controlHeight + Style.space(4)
          radius: Style.cornerRadius
          color: Style.normalFill
          borderSpec: searchInput.activeFocus && root.cursor < 0
            ? Border.controlSpec("focus", root.foreground, root.accent)
            : Border.controlSpec("normal", root.foreground, root.accent)

          // The padding and icon should focus the editor too.
          MouseArea {
            anchors.fill: parent
            cursorShape: Qt.IBeamCursor
            onClicked: { root.cursor = -1; searchInput.forceActiveFocus() }
          }

          Text {
            id: searchIcon
            anchors.left: parent.left
            anchors.leftMargin: Style.space(10)
            anchors.verticalCenter: parent.verticalCenter
            textFormat: Text.PlainText
            text: root.glyph(0xF0349)
            color: root.dim
            font.family: root.fontFamily
            font.pixelSize: Style.font.body
          }

          TextInput {
            id: searchInput
            focus: true
            clip: true
            activeFocusOnPress: true
            selectByMouse: true
            Keys.priority: Keys.BeforeItem
            Keys.forwardTo: [keys]
            Keys.onPressed: function(event) {
              if (event.modifiers & (Qt.AltModifier | Qt.MetaModifier)) event.accepted = true
            }
            anchors.left: searchIcon.right
            anchors.leftMargin: Style.space(8)
            anchors.right: parent.right
            anchors.rightMargin: Style.space(10)
            anchors.verticalCenter: parent.verticalCenter
            color: root.foreground
            selectionColor: Style.selectionFill
            font.family: root.fontFamily
            font.pixelSize: Style.font.body
            maximumLength: 200
            onTextEdited: root.cursor = -1

            Text {
              visible: searchInput.text === ""
              anchors.verticalCenter: parent.verticalCenter
              textFormat: Text.PlainText
              text: "Search, press Enter"
              color: root.dim
              font: searchInput.font
            }
          }
        }

        Row {
          width: parent.width
          spacing: Style.space(4)
          Repeater {
            model: root.tabLabels
            CursorSurface {
              required property string modelData
              required property int index
              width: (parent.width - Style.space(8)) / 3
              height: Style.space(26)
              foreground: root.foreground
              current: root.tabIndex === index
              hasCursor: tabMouse.containsMouse
              radius: Style.cornerRadius
              Text {
                anchors.centerIn: parent
                textFormat: Text.PlainText
                text: modelData
                color: root.tabIndex === index ? root.foreground : root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.bodySmall
                font.bold: root.tabIndex === index
              }
              MouseArea {
                id: tabMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: { root.setTab(index); searchInput.forceActiveFocus() }
              }
            }
          }
        }

        Text {
          width: parent.width
          visible: svc.searching || svc.error !== "" || (svc.lastQuery !== "" && svc.results.length === 0)
          textFormat: Text.PlainText
          wrapMode: Text.Wrap
          text: svc.searching ? "Searching…" : (svc.error !== "" ? svc.error : "No results")
          color: svc.error !== "" && !svc.searching ? root.urgent : root.dim
          font.family: root.fontFamily
          font.pixelSize: Style.font.bodySmall
        }

        Column {
          id: resultColumn
          width: parent.width
          spacing: Style.space(2)

          Repeater {
            model: svc.results
            ResultRow {
              required property var modelData
              required property int index
              width: resultColumn.width
              item: modelData
              rowIndex: index
            }
          }
        }
      }
    }
  }

  component TransportButton: CursorSurface {
    id: tb
    property string glyphText: ""
    property bool big: false
    signal activated()
    width: Style.space(big ? 48 : 40)
    height: width
    radius: width / 2
    foreground: root.foreground
    hasCursor: tbMouse.containsMouse
    bordered: true
    scale: tbMouse.pressed ? 0.95 : 1
    Behavior on scale { NumberAnimation { duration: Style.duration(80); easing.type: Easing.OutCubic } }

    Text {
      anchors.centerIn: parent
      textFormat: Text.PlainText
      text: tb.glyphText
      color: root.foreground
      font.family: root.fontFamily
      font.pixelSize: tb.big ? Style.font.display : Style.font.heading
    }
    MouseArea {
      id: tbMouse
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: tb.activated()
    }
  }

  component ResultRow: CursorSurface {
    id: row
    property var item: ({})
    property int rowIndex: 0
    foreground: root.foreground
    hasCursor: root.cursor === rowIndex
    implicitHeight: Style.space(48)
    height: implicitHeight

    MouseArea {
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onEntered: root.cursor = row.rowIndex
      onClicked: { root.cursor = row.rowIndex; root.playCursor() }
    }

    RowLayout {
      anchors.fill: parent
      anchors.leftMargin: Style.space(8)
      anchors.rightMargin: Style.space(8)
      spacing: Style.space(10)

      Rectangle {
        Layout.preferredWidth: Style.space(36)
        Layout.preferredHeight: Style.space(36)
        radius: Style.space(4)
        color: Style.normalFill
        clip: true
        Image {
          anchors.fill: parent
          visible: row.item.thumb !== ""
          source: row.item.thumb || ""
          asynchronous: true
          fillMode: Image.PreserveAspectCrop
          sourceSize: Qt.size(Style.space(72), Style.space(72))
        }
      }

      ColumnLayout {
        Layout.fillWidth: true
        spacing: 0
        Text {
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: row.item.title || ""
          color: root.foreground
          font.family: root.fontFamily
          font.pixelSize: Style.font.body
          elide: Text.ElideRight
        }
        Text {
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: Model.metaLine(row.item)
          color: root.dim
          font.family: root.fontFamily
          font.pixelSize: Style.font.bodySmall
          elide: Text.ElideRight
        }
      }

      Text {
        textFormat: Text.PlainText
        text: row.item.kind === "song" && row.item.duration > 0 ? Model.formatTime(row.item.duration) : ""
        color: root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
      }
    }
  }
}
