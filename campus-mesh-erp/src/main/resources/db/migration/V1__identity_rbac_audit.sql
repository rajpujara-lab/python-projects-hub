CREATE TABLE campuses (
    id UUID PRIMARY KEY,
    code VARCHAR(32) NOT NULL UNIQUE,
    name VARCHAR(200) NOT NULL,
    timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Kathmandu',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE faculties (
    id UUID PRIMARY KEY,
    campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
    code VARCHAR(32) NOT NULL,
    name VARCHAR(200) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_faculty_campus_code UNIQUE (campus_id, code)
);

CREATE INDEX ix_faculties_campus ON faculties(campus_id);

CREATE TABLE departments (
    id UUID PRIMARY KEY,
    campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
    faculty_id UUID REFERENCES faculties(id) ON DELETE SET NULL,
    code VARCHAR(32) NOT NULL,
    name VARCHAR(200) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_department_campus_code UNIQUE (campus_id, code)
);

CREATE INDEX ix_departments_campus ON departments(campus_id);
CREATE INDEX ix_departments_faculty ON departments(faculty_id);

CREATE TABLE rooms (
    id UUID PRIMARY KEY,
    campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
    department_id UUID REFERENCES departments(id) ON DELETE SET NULL,
    code VARCHAR(32) NOT NULL,
    name VARCHAR(200) NOT NULL,
    room_type VARCHAR(32) NOT NULL,
    capacity INTEGER NOT NULL CHECK (capacity >= 0),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_room_campus_code UNIQUE (campus_id, code)
);

CREATE INDEX ix_rooms_campus ON rooms(campus_id);
CREATE INDEX ix_rooms_department ON rooms(department_id);

CREATE TABLE users (
    id UUID PRIMARY KEY,
    username VARCHAR(100) NOT NULL UNIQUE,
    display_name VARCHAR(200) NOT NULL,
    email VARCHAR(320),
    password_hash VARCHAR(128) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE roles (
    id UUID PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,
    description TEXT NOT NULL,
    is_system BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE permissions (
    id UUID PRIMARY KEY,
    resource VARCHAR(100) NOT NULL,
    action VARCHAR(100) NOT NULL,
    CONSTRAINT uq_permission_resource_action UNIQUE (resource, action)
);

CREATE TABLE role_permissions (
    role_id UUID NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    permission_id UUID NOT NULL REFERENCES permissions(id) ON DELETE CASCADE,
    PRIMARY KEY (role_id, permission_id)
);

CREATE TABLE user_campus_roles (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
    department_id UUID REFERENCES departments(id) ON DELETE SET NULL,
    role_id UUID NOT NULL REFERENCES roles(id) ON DELETE RESTRICT,
    valid_from TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    valid_until TIMESTAMPTZ,
    CONSTRAINT uq_user_campus_role UNIQUE (
        user_id,
        campus_id,
        department_id,
        role_id
    )
);

CREATE INDEX ix_user_campus_role_lookup ON user_campus_roles(user_id, campus_id);
CREATE INDEX ix_user_campus_role_department ON user_campus_roles(department_id);

CREATE TABLE audit_logs (
    id UUID PRIMARY KEY,
    actor_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    actor_role VARCHAR(100) NOT NULL,
    campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
    department_id UUID REFERENCES departments(id) ON DELETE SET NULL,
    action VARCHAR(100) NOT NULL,
    entity_type VARCHAR(100) NOT NULL,
    entity_id VARCHAR(100) NOT NULL,
    before_json JSONB,
    after_json JSONB,
    reason TEXT,
    request_id VARCHAR(64) NOT NULL,
    severity VARCHAR(16) NOT NULL DEFAULT 'NORMAL',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX ix_audit_campus ON audit_logs(campus_id);
CREATE INDEX ix_audit_action ON audit_logs(action);
CREATE INDEX ix_audit_request ON audit_logs(request_id);
CREATE INDEX ix_audit_created ON audit_logs(created_at);

CREATE FUNCTION prevent_audit_log_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'audit_logs is append-only';
END;
$$;

CREATE TRIGGER trg_prevent_audit_log_mutation
BEFORE UPDATE OR DELETE ON audit_logs
FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_mutation();

