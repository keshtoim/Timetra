import QtQuick
import QtQuick.Controls

Rectangle {
    id: root
    property var tones: ({surface: 'white', text: 'black', muted: 'gray', accent: 'green', border: 'gray'})
    property var entries: []
    property bool compact: false
    property bool tips: true
    property bool large: false
    property int problemCount: 0
    property bool conflicting: false
    property string activeKey: 'schedule'
    signal navigate(string key)
    signal showHint(string message, int y)
    color: tones.surface
    clip: true
    Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: root.tones.border }
    Row {
        x: 14; y: 15; spacing: 10
        Rectangle {
            width: 30; height: 30; radius: 8; color: '#0f6e5c'
            Rectangle { x: 6; y: 7; width: 18; height: 4; color: 'white' }
            Rectangle { x: 9; y: 14; width: 5; height: 10; color: 'white' }
            Rectangle { x: 17; y: 14; width: 5; height: 6; color: '#83e6c0' }
        }
        Text { text: 'Timetra'; font.pixelSize: 22; font.weight: Font.DemiBold; color: root.tones.text; visible: !root.compact }
    }
    component Entry: AbstractButton {
        id: button
        required property var entry
        readonly property bool selected: entry.key === root.activeKey
        readonly property bool hasBadge: entry.key === 'check' && root.problemCount > 0
        readonly property color badgeColor: root.conflicting ? root.tones.conflict : root.tones.warn
        width: root.width - 16; height: root.large ? 45 : 40
        objectName: 'nav_' + entry.key
        text: entry.label
        hoverEnabled: true
        onClicked: root.navigate(entry.key)
        Keys.onReturnPressed: click()
        readonly property string hintText: (root.compact ? text + '. ' : '') + entry.hint
                                           + (hasBadge ? '. Найдено: ' + root.problemCount : '')
        onHoveredChanged: if (!hovered) root.showHint('', 0)
        onPressed: root.showHint('', 0)
        Timer {
            interval: 500
            running: button.hovered && root.tips && !button.pressed
            onTriggered: root.showHint(button.hintText, button.mapToItem(root, 0, button.height / 2).y)
        }
        background: Rectangle {
            radius: 5
            color: button.selected ? root.tones.accent_soft : button.hovered ? root.tones.hover : root.tones.surface
            border.color: button.visualFocus ? root.tones.accent : 'transparent'
            Behavior on color { ColorAnimation { duration: 110 } }
        }
        contentItem: Item {
            Text {
                anchors.verticalCenter: parent.verticalCenter; x: 12
                font.family: 'Segoe MDL2 Assets'; font.pixelSize: 17; text: button.entry.icon
                color: button.hasBadge && root.compact ? button.badgeColor : label.color
            }
            Text {
                id: label
                anchors.verticalCenter: parent.verticalCenter; x: 40
                width: parent.width - x - (badge.visible ? badge.width + 14 : 3)
                text: button.text; visible: !root.compact; elide: Text.ElideRight
                font.pointSize: root.large ? 12 : 10; font.weight: button.selected ? Font.DemiBold : Font.Normal
                color: button.selected ? root.tones.accent : root.tones.text
            }
            Rectangle {
                id: badge
                anchors.right: parent.right; anchors.rightMargin: 7; anchors.verticalCenter: parent.verticalCenter
                visible: !root.compact && button.hasBadge; radius: 5; width: count.width + 12; height: 21
                color: root.conflicting ? root.tones.conflict_soft : root.tones.warn_soft
                Text { id: count; anchors.centerIn: parent; text: root.problemCount; color: button.badgeColor; font.pixelSize: 12 }
            }
        }
    }
    Column {
        x: 8; y: 61; spacing: 3
        Repeater {
            model: root.entries
            Entry { required property var modelData; entry: modelData }
        }
    }
    Entry {
        x: 8; y: root.height - height - 8
        entry: ({key:'toggle', icon: root.compact ? '\ue76c' : '\ue76b',
                 label: root.compact ? 'Развернуть меню' : 'Свернуть меню',
                 hint: root.compact ? 'Показать подписи разделов' : 'Оставить только значки, чтобы расписанию было больше места'})
    }
}
