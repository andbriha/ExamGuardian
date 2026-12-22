#pragma once
#include <QHash>
#include <QStringList>

struct ProcessReport {
    QStringList restricted;
    QStringList mismatches;
    bool runtime = false;
    bool remote = false;
    bool complete = false;
    int inspectedFiles = 0;
};

// Owned by one scan worker. Keep only classifications from the previous pass.
class ProcessScanner {
public:
    ProcessReport scan();
private:
    struct Entry {
        qint64 size;
        qint64 modified;
        QString restricted;
        bool mismatch;
        bool runtime;
    };
    QHash<QString, Entry> cache;
};
