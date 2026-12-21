import QtQuick
import QtQuick.Shapes

Item {
    id: icon
    required property string symbol
    property color tint: "#08766d"
    property int size: 20
    implicitWidth: size
    implicitHeight: size
    Accessible.ignored: true

    // Paths share a 24-unit grid. Keep strokes proportional at high display scales.
    Shape {
        width: 24
        height: 24
        anchors.centerIn: parent
        scale: icon.size / 24
        ShapePath {
            fillColor: "transparent"
            strokeColor: icon.tint
            strokeWidth: 1.9
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathSvg {
                path: {
                    switch (icon.symbol) {
                    case "sliders": return "M3 7 H7 M11 7 H21 M3 17 H13 M17 17 H21 M7 5 H11 V9 H7 Z M13 15 H17 V19 H13 Z"
                    case "cube": return "M12 2 L21 7 V17 L12 22 L3 17 V7 Z M3 7 L12 12 L21 7 M12 12 V22"
                    case "process": return "M2 12 H6 L10 4 L14 20 L18 12 H22"
                    case "display": return "M3 4 H21 V17 H3 Z M12 17 V21 M8 21 H16"
                    case "keyboard": return "M2 5 H22 V19 H2 Z M6 9 H6.2 M10 9 H10.2 M14 9 H14.2 M18 9 H18.2 M6 12 H6.2 M10 12 H10.2 M14 12 H14.2 M18 12 H18.2 M8 15 H16"
                    case "focus": return "M3 9 V3 H9 M15 3 H21 V9 M21 15 V21 H15 M9 21 H3 V15 M16 12 A4 4 0 1 1 8 12 A4 4 0 1 1 16 12"
                    case "shield": return "M12 2 L21 5 V11 Q21 18 12 22 Q3 18 3 11 V5 Z M8 11 L11 14 L16 9"
                    case "clock": return "M22 12 A10 10 0 1 1 2 12 A10 10 0 1 1 22 12 M12 6 V12 L16 14"
                    case "camera": return "M3 6 H16 V18 H3 Z M16 10 L22 7 V17 L16 14"
                    case "book": return "M12 6 Q7 3 2 5 V19 Q7 17 12 20 Q17 17 22 19 V5 Q17 3 12 6 V20"
                    case "user": return "M16 7 A4 4 0 1 1 8 7 A4 4 0 1 1 16 7 M4 21 Q4 14 12 14 Q20 14 20 21"
                    case "lock": return "M5 10 H19 V21 H5 Z M8 10 V7 A4 4 0 0 1 16 7 V10 M12 14 V17"
                    case "server": return "M3 4 H21 V10 H3 Z M3 14 H21 V20 H3 Z M6 7 H7 M6 17 H7"
                    case "refresh": return "M20 9 A9 9 0 1 0 20 16 M20 3 V9 H14"
                    case "check": return "M4 12 L10 18 L20 6"
                    case "alert": return "M12 3 L22 21 H2 Z M12 10 V14 M12 17 V17.2"
                    case "notes": return "M5 3 H19 V21 H5 Z M9 8 H15 M9 12 H15 M9 16 H12"
                    case "next": return "M3 12 H21 M14 5 L21 12 L14 19"
                    case "back": return "M21 12 H3 M10 5 L3 12 L10 19"
                    case "play": return "M6 3 L21 12 L6 21 Z"
                    case "stop": return "M5 5 H19 V19 H5 Z"
                    default: return ""
                    }
                }
            }
        }
    }
}
