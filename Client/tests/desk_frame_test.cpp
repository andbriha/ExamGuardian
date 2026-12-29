#include "desk_analysis.h"
#include <QPainter>
#include <QtTest>

class DeskFrameTest : public QObject {
    Q_OBJECT
    static QImage frame(QRect sheet) {
        QImage image(224, 168, QImage::Format_RGB32);
        image.fill(QColor(74, 74, 74));
        QPainter painter(&image);
        painter.fillRect(sheet, QColor(235, 235, 235));
        return image;
    }
    static QImage polygonFrame(const QPolygon &poly, const QColor &bg = QColor(74, 74, 74)) {
        QImage image(224, 168, QImage::Format_RGB32);
        image.fill(bg);
        QPainter painter(&image);
        painter.setPen(Qt::NoPen);
        painter.setBrush(QColor(235, 235, 235));
        painter.drawPolygon(poly);
        return image;
    }
private slots:
    void pageScaleAndVisibility() {
        auto paper = [](QRect sheet) {
            return DeskAnalysis::analyze(frame(sheet), false).value("paper").toString();
        };
        const auto visible = DeskAnalysis::analyze(frame({64, 12, 96, 144}), false);
        QCOMPARE(visible.value("paper").toString(), "visible");
        QCOMPARE(visible.value("outline").toList().size(), 4);
        QVERIFY(visible.value("pagePercent").toInt() > 20);
        for (const auto &pt : visible.value("outline").toList()) {
            const auto map = pt.toMap();
            QVERIFY(map.value("x").toDouble() > 0.0 && map.value("x").toDouble() < 1.0);
            QVERIFY(map.value("y").toDouble() > 0.0 && map.value("y").toDouble() < 1.0);
        }
        QCOMPARE(paper({90, 64, 45, 65}), "small");
        QCOMPARE(paper({12, 8, 196, 152}), "tight");
        QCOMPARE(paper({-10, 12, 96, 144}), "cropped");
        const auto blocked = DeskAnalysis::analyze(frame({}), false);
        QVERIFY(blocked.value("blocked").toBool());
        QVERIFY(blocked.value("outline").toList().isEmpty());
        QCOMPARE(blocked.value("pagePercent").toInt(), 0);
    }
    void tiltedAndPartialSheets() {
        const QPolygon steep({{86, 20}, {138, 20}, {190, 148}, {34, 148}});
        const auto tilted = DeskAnalysis::analyze(polygonFrame(steep), false);
        QCOMPARE(tilted.value("paper").toString(), "tilted");
        QCOMPARE(tilted.value("outline").toList().size(), 4);

        QImage occluded = frame({54, 14, 116, 140});
        QPainter(&occluded).fillRect(122, 48, 52, 72, QColor(74, 74, 74));
        const auto partial = DeskAnalysis::analyze(occluded, false);
        QCOMPARE(partial.value("paper").toString(), "partial");
        QCOMPARE(partial.value("outline").toList().size(), 4);

        const QPolygon warmSheet({{60, 14}, {160, 18}, {164, 150}, {56, 148}});
        const auto warm = DeskAnalysis::analyze(polygonFrame(warmSheet, QColor(128, 88, 54)), false);
        QCOMPARE(warm.value("paper").toString(), "visible");
    }
    void distinctViews() {
        const auto desk = frame({42, 14, 95, 140});
        QVERIFY(DeskAnalysis::sameView(desk, desk));
        QVERIFY(DeskAnalysis::sameView(desk, frame({224 - 42 - 95, 14, 95, 140})));
        QVERIFY(!DeskAnalysis::sameView(desk, frame({82, 45, 110, 80})));
        QVERIFY(!DeskAnalysis::sameView(frame({}), frame({})));
        QVERIFY(!DeskAnalysis::sameView({}, desk));
    }
};

QTEST_GUILESS_MAIN(DeskFrameTest)
#include "desk_frame_test.moc"
