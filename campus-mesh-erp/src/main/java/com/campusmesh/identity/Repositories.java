package com.campusmesh.identity;

import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

interface CampusRepository extends JpaRepository<Campus, UUID> {
    Optional<Campus> findByCode(String code);
}

interface DepartmentRepository extends JpaRepository<Department, UUID> {}

interface UserRepository extends JpaRepository<User, UUID> {
    Optional<User> findByUsername(String username);
}

interface RoleRepository extends JpaRepository<Role, UUID> {
    Optional<Role> findByName(String name);
}

interface PermissionRepository extends JpaRepository<Permission, UUID> {
    Optional<Permission> findByResourceAndAction(String resource, String action);
}

interface UserCampusRoleRepository extends JpaRepository<UserCampusRole, UUID> {
    @Query("""
        select upr from UserCampusRole upr
        where upr.userId = :userId
          and upr.campusId = :campusId
          and upr.validFrom <= :now
          and (upr.validUntil is null or upr.validUntil > :now)
        """)
    List<UserCampusRole> findActiveByUserAndCampus(
            @Param("userId") UUID userId,
            @Param("campusId") UUID campusId,
            @Param("now") Instant now
    );
}

interface AuditLogRepository extends JpaRepository<AuditLog, UUID> {
    List<AuditLog> findByCampusIdOrderByCreatedAtDesc(UUID campusId, Pageable pageable);
}

