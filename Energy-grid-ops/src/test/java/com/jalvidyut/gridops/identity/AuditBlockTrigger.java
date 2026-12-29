package com.jalvidyut.gridops.identity;

import java.sql.Connection;
import java.sql.SQLException;
import org.h2.api.Trigger;

public class AuditBlockTrigger implements Trigger {
    @Override
    public void init(
            Connection connection,
            String schemaName,
            String triggerName,
            String tableName,
            boolean before,
            int type
    ) {}

    @Override
    public void fire(
            Connection connection,
            Object[] oldRow,
            Object[] newRow
    ) throws SQLException {
        throw new SQLException("audit_logs is append-only");
    }

    @Override
    public void close() {}

    @Override
    public void remove() {}
}

